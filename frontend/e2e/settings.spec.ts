import { expect, test, type Page } from "@playwright/test";

import type { SettingsPatch, SettingsRead } from "../src/lib/types";
import { detail, ME, mockApi, type Reply } from "./mock";
import { GROUPS, initial, SECRETS } from "./settingsFixture";

/**
 * The Settings page: each section's save, a validation error and a reset.
 * Every API call is mocked, so nothing is saved for real.
 */

/** What the backend does with a PATCH: null goes back to the fallback. */
function apply(s: SettingsRead, patch: SettingsPatch): SettingsRead {
  const next = structuredClone(s);
  const v = next.values as unknown as Record<string, Record<string, unknown>>;
  const fb = next.fallback as unknown as Record<string, Record<string, unknown>>;
  for (const g of GROUPS) {
    const p = (patch as Record<string, Record<string, unknown> | null | undefined>)[g];
    if (p === undefined) continue;
    for (const f of Object.keys(fb[g])) {
      if (p !== null && !(f in p)) continue;
      const val = p === null ? null : p[f];
      v[g][f] = val === null ? fb[g][f] : val;
      next.source[`${g}.${f}`] = val === null ? "default" : "saved";
    }
  }
  for (const d of ["search", "companies"] as const) {
    if (!(d in patch)) continue;
    const val = patch[d];
    (next.values as unknown as Record<string, unknown>)[d] = val ?? structuredClone(next.fallback[d]);
    next.source[d] = val ? "saved" : "default";
  }
  return next;
}

type Mock = { patches: SettingsPatch[]; previews: unknown[]; checks: unknown[]; secrets: unknown[] };

async function settingsApi(page: Page, extra: Record<string, Reply | ((r: never) => Reply)> = {}): Promise<Mock> {
  let state = initial();
  const m: Mock = { patches: [], previews: [], checks: [], secrets: [] };
  await mockApi(page, {
    "GET /settings": () => ({ json: state }),
    "PATCH /settings": (route) => {
      const body = route.request().postDataJSON() as SettingsPatch;
      m.patches.push(body);
      state = apply(state, body);
      return { json: state };
    },
    "GET /ingest/sources": {
      json: [
        { name: "remotive", description: "ZZ fixture remote jobs.", scheduled: true },
        { name: "jobindex", description: "ZZ fixture Danish jobs.", scheduled: false },
      ],
    },
    "GET /ingest/runs": {
      json: [
        {
          id: "00000000-0000-4000-8000-0000000a0001",
          source: "remotive",
          trigger: "schedule",
          started_at: "2026-01-01T09:00:00Z",
          finished_at: "2026-01-01T09:01:00Z",
          ok: true,
          fetched: 20,
          new: 7,
          rejected: 3,
          duplicate: 9,
          filtered: 1,
          errors: 0,
          error: null,
        },
      ],
    },
    "POST /settings/search/preview": (route) => {
      m.previews.push(route.request().postDataJSON());
      return { json: { days: 7, jobs: 6, hard_filtered: 2, scores: [80, 60, 55, 40] } };
    },
    "POST /settings/companies/check": (route) => {
      m.checks.push(route.request().postDataJSON());
      return { json: { ok: true, jobs: 12, company: "ZZ Fixture Corp", detail: "Found the board: 12 job(s) listed." } };
    },
    "GET /settings/secrets": { json: SECRETS },
    "PUT /settings/secrets/groq": (route) => {
      m.secrets.push(route.request().postDataJSON());
      return { json: { ...SECRETS, groq: { ...SECRETS.groq, own_key: true, source: "own", daily_tokens: null } } };
    },
    "PUT /settings/secrets/imap": (route) => {
      m.secrets.push(route.request().postDataJSON());
      const imap = { source: "saved", host: "imap.zz.example", port: 993, user: "zz@example.com", password_set: true };
      return { json: { ...SECRETS, imap } };
    },
    "POST /settings/test/groq": {
      json: { ok: true, detail: "Connected. Model zz-model is available.", latency_ms: 120 },
    },
    "POST /settings/test/imap": {
      json: { ok: false, detail: "No alerts mailbox: add one in Settings, Connections.", latency_ms: 0 },
    },
    ...(extra as Record<string, Reply>),
  });
  return m;
}

async function open(page: Page, section = "schedule") {
  await page.goto(`/settings#${section}`);
  await page.waitForSelector(`a[data-section="${section}"][aria-current="page"]`);
  await page.waitForTimeout(800); // hydrated
}

const box = (page: Page, name: string) => page.getByRole("textbox", { name, exact: true });
const save = (page: Page) => page.keyboard.press("ControlOrMeta+s");
const saved = (page: Page) => expect(page.getByTestId("save-state")).toHaveText("All changes saved");

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test.describe("settings", () => {
  test("schedule: clock strip, source toggles, save with mod+s", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page);
    const strip = page.getByTestId("clock-strip");
    await expect(strip.locator("li[data-on]")).toHaveText(["00", "06", "12", "18"]);
    await expect(page.locator('tr[data-source="remotive"]')).toContainText("ZZ fixture remote jobs.");
    await expect(page.locator('tr[data-source="remotive"] td').nth(3)).toHaveText("7");
    await expect(page.getByTestId("next-runs")).toContainText("Next runs:");

    await box(page, "First run").fill("7");
    await box(page, "Every").fill("8");
    await expect(strip.locator("li[data-on]")).toHaveText(["07", "15", "23"]);
    await page.getByLabel("Run JobIndex on the schedule").check();
    await page.getByLabel("Record postings").check();
    await expect(page.locator('a[data-section="schedule"] [data-testid="dirty"]')).toBeVisible();
    await expect(page.getByTestId("save-state")).toHaveText("Unsaved changes: Schedule");

    // Saves from inside an input too.
    await box(page, "First run").focus();
    await save(page);
    await saved(page);
    expect(m.patches).toEqual([
      { schedule: { sources: ["remotive", "jobindex"], first_hour: 7, every_hours: 8, record_postings: true } },
    ]);
    await expect(page.locator('a[data-section="schedule"] [data-testid="dirty"]')).toHaveCount(0);
  });

  test("schedule: an out-of-range hour isn't sent", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page);
    await box(page, "First run").fill("25");
    await expect(page.locator('[data-field="schedule.first_hour"] [role=alert]')).toHaveText("Between 0 and 23.");
    await expect(page.getByTestId("next-runs")).toContainText("fix the fields");
    await save(page);
    await expect(page.getByText(/Not saved: 1 field needs fixing/)).toBeVisible();
    expect(m.patches).toEqual([]);
    await box(page, "First run").fill("5");
    await expect(page.locator('[data-field="schedule.first_hour"] [role=alert]')).toHaveCount(0);
  });

  test("schedule: reset sources to the default sends null", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page);
    const field = page.locator('[data-field="schedule.sources"]');
    await expect(field.getByTestId("source")).toHaveText("saved");
    await page.getByRole("button", { name: "Reset Sources" }).click();
    await expect(page.getByLabel("Run Remotive on the schedule")).not.toBeChecked();
    await expect(page.getByTestId("next-runs")).toHaveText("No source is on, so the worker doesn't run.");
    await page.getByRole("button", { name: /^Save/ }).click();
    await saved(page);
    expect(m.patches).toEqual([{ schedule: { sources: null } }]);
    await expect(field.getByTestId("source")).toHaveText("default");
    await expect(page.getByRole("button", { name: "Reset Sources" })).toHaveCount(0);
  });

  test("search: threshold preview, save, a server error and reset", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page, "search");
    const preview = page.getByTestId("threshold-preview");
    await expect(preview).toContainText("3 of 6 jobs ingested in the last 7 days would be queued at 50");
    await expect(preview).toContainText("2 rejected by hard filters");

    // Moving the threshold recounts without asking the API again.
    const calls = m.previews.length;
    await box(page, "Threshold").fill("70");
    await expect(preview).toContainText(
      "1 of 6 jobs ingested in the last 7 days would be queued at 70 (3 at the saved 50)",
    );
    expect(m.previews.length).toBe(calls);
    expect((m.previews[0] as { threshold: number }).threshold).toBe(0);

    // A weight change rescores.
    await box(page, "Skills").fill("60");
    await expect.poll(() => m.previews.length).toBeGreaterThan(calls);
    await expect(page.locator('[data-field="search.weights.skills"]')).toContainText("50% of the score");

    await save(page);
    await saved(page);
    const sent = m.patches[0].search!;
    expect(sent.threshold).toBe(70);
    expect(sent.weights?.skills).toBe(60);
    expect(Object.keys(m.patches[0])).toEqual(["search"]);

    // Reset one list back to search.json's.
    await page.getByRole("button", { name: "Reset Blocked titles" }).click();
    await expect(box(page, "Blocked titles")).toHaveValue("ZZ intern\nZZ sales");
    await save(page);
    await saved(page);
    expect(m.patches[1].search?.blocked_titles).toEqual(["ZZ intern", "ZZ sales"]);
  });

  test("search: a 422 from the API shows on its field", async ({ page }) => {
    await settingsApi(page, {
      "PATCH /settings": {
        status: 422,
        json: {
          detail: [{ loc: ["body", "search", "blocked_keywords", 0], msg: "Value error, ZZ fixture: no commas" }],
        },
      },
    });
    await open(page, "search");
    await box(page, "Blocked keywords").fill("a, b");
    await save(page);
    await expect(page.locator('[data-field="search.blocked_keywords"]').getByRole("alert")).toHaveText(
      "ZZ fixture: no commas",
    );
    await expect(page.locator('a[data-section="search"]')).toContainText("!");
    await expect(page.getByTestId("save-state")).toContainText("Unsaved changes: Search preferences");
    await box(page, "Blocked keywords").fill("a");
    await expect(page.locator('[data-field="search.blocked_keywords"]').getByRole("alert")).toHaveCount(0);
  });

  test("companies: add, check, validate, save and reset", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page, "companies");
    await expect(page.locator('tr[data-company="zzfixture"]')).toBeVisible();

    await page.getByRole("button", { name: "Add company" }).click();
    const slug = page.getByLabel("Slug for new company");
    await slug.fill("zz bad");
    await expect(page.getByText("Letters, digits, '.', '_' and '-' only.")).toBeVisible();
    await save(page);
    expect(m.patches).toEqual([]);

    await page.getByLabel("Slug for zz bad", { exact: true }).fill("zzother");
    const row = page.locator('tr[data-company="zzother"]');
    await row.getByLabel("Platform for zzother").selectOption("lever");
    await row.getByRole("button", { name: "Check" }).click();
    await expect(row.getByTestId("company-check")).toContainText("Found the board: 12 job(s) listed.");
    expect(m.checks).toEqual([{ platform: "lever", slug: "zzother" }]);
    await row.getByRole("button", { name: /Use .ZZ Fixture Corp./ }).click();
    await expect(row.getByRole("textbox", { name: "Company name for ZZ Fixture Corp" })).toHaveValue("ZZ Fixture Corp");

    await save(page);
    await saved(page);
    expect(m.patches[0].companies).toEqual({
      greenhouse: [{ slug: "zzfixture", name: null }],
      lever: [{ slug: "zzother", name: "ZZ Fixture Corp" }],
      ashby: [],
      workable: [],
    });

    await page.getByRole("button", { name: "Reset Boards (2)" }).click();
    await expect(page.locator("tr[data-company]")).toHaveCount(0);
    await save(page);
    await saved(page);
    expect(m.patches[1]).toEqual({ companies: null });
  });

  // The field groups saved field by field: one edit, one bad value, one reset each.
  for (const c of [
    { section: "sources", path: "ingestion", field: "dedupe_days", label: "Duplicate window", bad: "-1", good: "7" },
    { section: "auto-tailor", path: "auto_tailor", field: "top_n", label: "Jobs per day", bad: "51", good: "5" },
    { section: "alerts", path: "alerts", field: "lookback_days", label: "Look back", bad: "0", good: "10" },
    { section: "resume", path: "resume", field: "max_pages", label: "Page limit", bad: "x", good: "1" },
  ]) {
    test(`${c.section}: save, validation error and reset`, async ({ page }) => {
      const m = await settingsApi(page);
      await open(page, c.section);
      const input = box(page, c.label);
      const field = page.locator(`[data-field="${c.path}.${c.field}"]`);

      await input.fill(c.bad);
      await expect(field.getByRole("alert")).toBeVisible();
      await save(page);
      expect(m.patches).toEqual([]);

      await input.fill(c.good);
      await expect(field.getByRole("alert")).toHaveCount(0);
      await save(page);
      await saved(page);
      expect(m.patches).toEqual([{ [c.path]: { [c.field]: Number(c.good) } }]);
      await expect(field.getByTestId("source")).toHaveText("saved");

      await page.getByRole("button", { name: `Reset ${c.label}` }).click();
      await save(page);
      await saved(page);
      expect(m.patches[1]).toEqual({ [c.path]: { [c.field]: null } });
      await expect(field.getByTestId("source")).toHaveText("default");
    });
  }

  test("alerts: the label can't be empty", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page, "alerts");
    await expect(page.locator('[data-field="alerts.label"]').getByTestId("source")).toHaveText(".env");
    await box(page, "Label").fill("");
    await expect(page.locator('[data-field="alerts.label"]').getByRole("alert")).toHaveText("Required.");
    await save(page);
    expect(m.patches).toEqual([]);
  });

  test("unsaved changes: discard, and the guard before leaving", async ({ page }) => {
    await settingsApi(page);
    await open(page, "auto-tailor");
    await box(page, "Jobs per day").fill("3");
    // Switching sections keeps the edit.
    await page.locator('a[data-section="schedule"]').click();
    await page.locator('a[data-section="auto-tailor"]').click();
    await expect(box(page, "Jobs per day")).toHaveValue("3");

    page.once("dialog", (d) => void d.dismiss());
    await page.getByRole("link", { name: "Queue" }).click();
    await expect(page).toHaveURL(/\/settings/);

    await page.getByRole("button", { name: "Discard" }).click();
    await expect(box(page, "Jobs per day")).toHaveValue("0");
    await saved(page);

    let asked = false;
    page.once("dialog", (d) => {
      asked = true;
      void d.accept();
    });
    await box(page, "Jobs per day").fill("4");
    await page.getByRole("link", { name: "Ingestion" }).click();
    await expect(page).toHaveURL(/\/ingest$/, { timeout: 60_000 }); // the dev server may compile it first
    expect(asked).toBe(true);
  });

  test("connections: own key and mailbox, never shown back", async ({ page }) => {
    const m = await settingsApi(page);
    await open(page, "connections");
    await expect(page.getByTestId("groq-key").getByRole("note")).toContainText(
      "Apta's key: 1,200 tokens used in the last 24 hours of your 50,000 a day",
    );
    await expect(page.getByTestId("mailbox").getByRole("note")).toContainText("Not set up");

    await page.getByLabel("Your Groq API key").fill("gsk_zz_fixture_key");
    await page.getByRole("button", { name: "Save key" }).click();
    await expect(page.getByTestId("groq-key").getByRole("note")).toContainText("Using your own key");
    await expect(page.getByLabel("Your Groq API key")).toHaveValue("");
    await expect(page.getByRole("button", { name: "Remove my key" })).toBeVisible();

    const save = page.getByRole("button", { name: "Save mailbox" });
    await page.getByLabel("Login").fill("zz@example.com");
    await expect(save).toBeDisabled(); // the first time needs the password
    await page.getByLabel("App password").fill("zz-fixture-pass");
    await save.click();
    await expect(page.getByTestId("mailbox").getByRole("note")).toContainText("Reading zz@example.com");
    await expect(page.getByLabel("App password")).toHaveValue("");
    expect(m.secrets).toEqual([
      { api_key: "gsk_zz_fixture_key" },
      { host: "imap.gmail.com", port: 993, user: "zz@example.com", password: "zz-fixture-pass" },
    ]);

    await page.getByRole("button", { name: "Test Groq" }).click();
    await expect(page.getByTestId("test-groq").getByRole("status")).toContainText("Model zz-model is available");
    await page.getByRole("button", { name: "Test Alerts mailbox" }).click();
    await expect(page.getByTestId("test-imap").getByRole("status")).toContainText("No alerts mailbox");
  });

  test("people: invite, refuse a repeat, remove with typed confirmation", async ({ page }) => {
    const other = {
      ...ME,
      id: "00000000-0000-4000-8000-00000000a002",
      email: "zz.friend@example.com",
      name: null,
      is_admin: false,
      last_login_at: null,
    };
    let users = [ME, other];
    const calls: string[] = [];
    await settingsApi(page, {
      "GET /auth/users": () => ({ json: users }),
      "POST /auth/users": (route: { request: () => { postDataJSON: () => { email: string } } }) => {
        const { email } = route.request().postDataJSON();
        calls.push(`invite ${email}`);
        if (users.some((u) => u.email === email)) return { status: 409, json: detail("Already invited") };
        const u = { ...other, id: "00000000-0000-4000-8000-00000000a003", email };
        users = [...users, u];
        return { status: 201, json: u };
      },
      [`DELETE /auth/users/${other.id}`]: () => {
        calls.push(`remove ${other.id}`);
        users = users.filter((u) => u.id !== other.id);
        return { status: 204, body: "" };
      },
    });
    await open(page, "people");
    const table = page.getByTestId("people");
    await expect(table.locator(`tr[data-email="${ME.email}"]`)).toContainText("(you)");
    await expect(table.locator(`tr[data-email="${ME.email}"]`).getByRole("button")).toHaveCount(0);
    await expect(table.locator(`tr[data-email="${other.email}"]`)).toContainText("Not yet");

    const email = page.getByLabel("Google account email");
    await email.fill("not-an-email");
    await expect(page.getByRole("button", { name: "Invite" })).toBeDisabled();
    await email.fill("  ZZ.New@Example.com ");
    await page.getByRole("button", { name: "Invite" }).click();
    await expect(table.locator('tr[data-email="zz.new@example.com"]')).toBeVisible();
    await expect(email).toHaveValue("");

    await email.fill(other.email);
    await page.getByRole("button", { name: "Invite" }).click();
    await expect(page.getByText(`${other.email} is already invited.`)).toBeVisible();

    await table.locator(`tr[data-email="${other.email}"]`).getByRole("button", { name: "Remove" }).click();
    const dialog = page.getByRole("dialog");
    const confirm = dialog.getByRole("button", { name: "Remove and delete their data" });
    await expect(confirm).toBeDisabled();
    await dialog.getByLabel("Type their email to confirm").fill(other.email);
    await confirm.click();
    await expect(dialog).toBeHidden();
    await expect(table.locator(`tr[data-email="${other.email}"]`)).toHaveCount(0);
    expect(calls).toEqual(["invite zz.new@example.com", `invite ${other.email}`, `remove ${other.id}`]);
  });

  test("people: hidden from non-admins", async ({ page }) => {
    await settingsApi(page, { "GET /auth/me": { json: { ...ME, is_admin: false } } });
    await open(page, "connections");
    await expect(page.locator('a[data-section="people"]')).toHaveCount(0);
  });

  test("settings fail to load", async ({ page }) => {
    await mockApi(page, { "GET /settings": { status: 500, json: detail("ZZ fixture: boom") } });
    await page.goto("/settings");
    await expect(page.getByText("Couldn't load settings.")).toBeVisible();
    await expect(page.getByText("ZZ fixture: boom")).toBeVisible();
  });
});
