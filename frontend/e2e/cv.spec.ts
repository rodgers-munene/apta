import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import type { MasterCV, MasterCVCreate, MasterCVData, MasterCVVersion, SettingsRead } from "../src/lib/types";
import { detail, mockApi, type Reply } from "./mock";

/**
 * Settings → Master CV: versions, activate, diff, preview, edit (always a new
 * version), JSON import and export. Every call is mocked with "ZZ" fixture CVs,
 * so no real CV is read or written.
 */

const V1 = "00000000-0000-4000-8000-00000000c101";
const V2 = "00000000-0000-4000-8000-00000000c102";

const base: MasterCVData = {
  basics: {
    name: "ZZ Fixture Person",
    email: "zz@example.invalid",
    headline: "ZZ Backend Engineer",
    summary: "ZZ summary one.",
    links: [{ label: "ZZ site", url: "https://zz.example.invalid/" }],
  },
  skills: [{ category: "Languages", keywords: ["Python", "Go"] }],
  experience: [
    {
      id: "exp-zz",
      company: "ZZ Corp",
      title: "Engineer",
      start: "2020-01",
      tech: ["Python"],
      highlights: [{ id: "exp-zz-h1", text: "ZZ built a service.", metrics: [], keywords: ["FastAPI"] }],
    },
  ],
  projects: [],
  education: [{ institution: "ZZ University", degree: "BSc", details: [] }],
  certifications: [],
  languages: [],
};

function v2data(): MasterCVData {
  const d = structuredClone(base);
  d.basics.summary = "ZZ summary two.";
  d.experience[0].highlights[0].text = "ZZ built a faster service.";
  d.experience.unshift({
    id: "exp-zz2",
    company: "ZZ Newco",
    title: "Senior Engineer",
    start: "2024-02",
    tech: [],
    highlights: [],
  });
  d.skills[0].keywords = ["Python", "Rust"];
  return d;
}

const settings: SettingsRead = {
  values: {
    schedule: { sources: [], first_hour: 6, every_hours: 6, utc_offset_hours: 3, record_postings: false },
    ingestion: { max_age_days: 14, dedupe_days: 30, title_keywords: [], search_terms: [], jobindex_max_details: 40 },
    search: {
      threshold: 40,
      target_titles: [],
      levels: [],
      years_experience: null,
      remote_only: false,
      onsite_locations: [],
      blocked_titles: [],
      blocked_keywords: [],
      skip_companies: [],
      max_age_days: null,
      employment_types: { full_time: true, part_time: true, contract: true, internship: true },
      extra_skills: [],
      ignore_skills: [],
      weights: { skills: 40, title: 25, seniority: 15, freshness: 10, remote: 10 },
    },
    companies: { greenhouse: [], lever: [], ashby: [], workable: [] },
    auto_tailor: { top_n: 0, daily_token_limit: 0 },
    alerts: { label: "ZZ-alerts", lookback_days: 3, max_descriptions: 30 },
    resume: { page_size: "A4", max_pages: 2, omit_skill_groups: [] },
  },
  fallback: undefined as never,
  source: {},
  updated_at: {},
  warnings: [],
};
settings.fallback = structuredClone(settings.values);

type Mock = { creates: MasterCVCreate[]; activations: string[]; previews: unknown[] };

async function cvApi(page: Page, opts: { createReply?: Reply; empty?: boolean } = {}): Promise<Mock> {
  const t = (n: number) => `2026-0${n}-01T09:00:00Z`;
  let cvs: MasterCV[] = opts.empty
    ? []
    : [
        { id: V2, label: "ZZ second", version: 2, is_active: true, created_at: t(2), updated_at: t(2), data: v2data() },
        { id: V1, label: "ZZ first", version: 1, is_active: false, created_at: t(1), updated_at: t(1), data: base },
      ];
  const drafts: Record<string, number> = { [V1]: 3, [V2]: 1 };
  const m: Mock = { creates: [], activations: [], previews: [] };
  const routes: Record<string, Reply | ((r: never) => Reply)> = {
    "GET /settings": { json: settings },
    "GET /ingest/sources": { json: [] },
    "GET /cv/versions": () => ({
      json: cvs.map((c): MasterCVVersion => ({
        id: c.id,
        label: c.label,
        version: c.version,
        is_active: c.is_active,
        created_at: c.created_at,
        drafts: drafts[c.id] ?? 0,
      })),
    }),
    "POST /cv": (route: { request(): { postDataJSON(): unknown } }) => {
      const body = route.request().postDataJSON() as MasterCVCreate;
      m.creates.push(body);
      if (opts.createReply) return opts.createReply;
      const version = Math.max(0, ...cvs.map((c) => c.version)) + 1;
      const id = `00000000-0000-4000-8000-00000000c1${String(version).padStart(2, "0")}`;
      if (body.activate) cvs = cvs.map((c) => ({ ...c, is_active: false }));
      const row: MasterCV = {
        id,
        label: body.label ?? "Default",
        version,
        is_active: !!body.activate,
        created_at: t(Math.min(version, 9)),
        updated_at: t(Math.min(version, 9)),
        data: body.data as MasterCVData,
      };
      cvs = [row, ...cvs];
      return { status: 201, json: row };
    },
    "POST /cv/preview": (route: { request(): { postDataJSON(): unknown } }) => {
      const body = route.request().postDataJSON() as MasterCVData;
      m.previews.push(body);
      return { body: `<html><head></head><body><h1>${body.basics.name}</h1><p>unsaved preview</p></body></html>` };
    },
  };
  for (const id of [V1, V2, ...["03", "04"].map((n) => `00000000-0000-4000-8000-00000000c1${n}`)]) {
    routes[`GET /cv/${id}`] = () => {
      const cv = cvs.find((c) => c.id === id);
      return cv ? { json: cv } : { status: 404, json: detail("not found") };
    };
    routes[`GET /cv/${id}/preview`] = () => {
      const cv = cvs.find((c) => c.id === id)!;
      return { body: `<html><head></head><body><h1>${cv.data.basics.name}</h1><p>v${cv.version}</p></body></html>` };
    };
    routes[`POST /cv/${id}/activate`] = () => {
      m.activations.push(id);
      cvs = cvs.map((c) => ({ ...c, is_active: c.id === id }));
      return { json: cvs.find((c) => c.id === id) };
    };
  }
  await mockApi(page, routes as Record<string, Reply>);
  return m;
}

async function open(page: Page) {
  await page.goto("/settings#cv");
  await page.waitForSelector('a[data-section="cv"][aria-current="page"]');
  await page.waitForTimeout(800); // hydrated
}

const region = (page: Page) => page.getByRole("region", { name: "Edit CV" });
const group = (page: Page, name: string) => page.getByRole("group", { name, exact: true });
const field = (scope: ReturnType<Page["locator"]>, name: string) => scope.getByRole("textbox", { name, exact: true });
const row = (page: Page, v: number) => page.locator(`tr[data-version="${v}"]`);
const previewFrame = (page: Page, testid: string) => page.getByTestId(testid).frameLocator("iframe").locator("body");

// Never press keys in some other app that happens to hold the port.
test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus) return;
  await expect(page).toHaveTitle("Apta");
});

test.describe("master CV", () => {
  test("versions: drafts used, preview, PDF links and making an older one active", async ({ page }) => {
    const m = await cvApi(page);
    await open(page);

    await expect(row(page, 2)).toContainText("ZZ second");
    await expect(row(page, 2)).toContainText("Active");
    await expect(row(page, 2).getByTestId("drafts")).toHaveText("1");
    await expect(row(page, 1).getByTestId("drafts")).toHaveText("3");

    // The active version is previewed with the resume template.
    await expect(previewFrame(page, "cv-preview")).toContainText("v2");
    await expect(page.getByRole("link", { name: "Download PDF" })).toHaveAttribute(
      "href",
      new RegExp(`/cv/${V2}/pdf\\?download=true$`),
    );
    await page.getByRole("button", { name: "Preview v1" }).click();
    await expect(previewFrame(page, "cv-preview")).toContainText("v1");
    await expect(page.getByRole("link", { name: "Open PDF" })).toHaveAttribute("href", new RegExp(`/cv/${V1}/pdf$`));

    await page.getByRole("button", { name: "Make v1 active" }).click();
    await expect(row(page, 1)).toContainText("Active");
    await expect(page.getByRole("button", { name: "Make v2 active" })).toBeVisible();
    expect(m.activations).toEqual([V1]);
  });

  test("compare two versions", async ({ page }) => {
    await cvApi(page);
    await open(page);

    await expect(page.getByRole("button", { name: "Compare selected" })).toBeDisabled();
    // Picked newest first; the diff still reads old → new.
    await page.getByLabel("Compare v2").check();
    await page.getByLabel("Compare v1").check();
    await page.getByRole("button", { name: "Compare selected" }).click();

    const diff = page.getByTestId("cv-diff");
    await expect(diff).toContainText("v1 → v2");
    const changes = diff.getByRole("list", { name: "Changes" }).locator("li");
    await expect(changes.filter({ hasText: "Contact › summary" })).toContainText("ZZ summary one.");
    await expect(changes.filter({ hasText: "Contact › summary" })).toContainText("ZZ summary two.");
    await expect(changes.filter({ hasText: "Experience › ZZ Newco" })).toHaveAttribute("data-kind", "added");
    // Matched by id, so the new role at the top doesn't make the old one look changed.
    await expect(changes.filter({ hasText: "Experience › ZZ Corp › Highlight › exp-zz-h1 › text" })).toContainText(
      "ZZ built a faster service.",
    );
    await expect(changes.filter({ hasText: "Experience › ZZ Corp › company" })).toHaveCount(0);
    const skills = changes.filter({ hasText: "Skills › Languages › keywords" });
    await expect(skills.locator("del")).toHaveText("Go");
    await expect(skills.locator("ins")).toHaveText("Rust");
  });

  test("edit: validation, preview of the edits, save as a new version with mod+s", async ({ page }) => {
    const m = await cvApi(page);
    await open(page);

    await page.getByRole("button", { name: "Edit from v1" }).click();
    const ed = region(page);
    await expect(page.getByTestId("cv-edit-state")).toContainText("Editing a copy of v1 · 0 changes");

    await field(ed, "Summary").fill("ZZ edited summary.");
    const role = group(page, "Role 1: ZZ Corp");
    await field(role, "Start").fill("2020-13");
    await expect(role.getByRole("alert")).toHaveText("Use YYYY-MM, e.g. 2024-03.");
    await field(role, "Tech").fill("Python, Postgres, ");
    await role.getByRole("button", { name: "Add highlight" }).click();
    const h2 = group(page, "Role 1 highlight 2");
    await expect(field(h2, "Id")).toHaveValue("exp-zz-h2");

    // The new highlight's text is empty and the date is invalid: nothing is sent.
    await page.keyboard.press("ControlOrMeta+s");
    await expect(page.getByText("Not saved: 2 fields need fixing.")).toBeVisible();
    await expect(h2.getByRole("alert")).toHaveText("Required.");
    expect(m.creates).toHaveLength(0);

    await field(role, "Start").fill("2020-03");
    await field(h2, "Text").fill("ZZ cut costs by a third.");
    await field(role, "End").fill("");
    await expect(page.getByTestId("dirty")).toBeVisible();

    await page.getByRole("button", { name: "Preview edits" }).click();
    await expect(previewFrame(page, "cv-edit-preview")).toContainText("unsaved preview");
    expect((m.previews[0] as MasterCVData).basics.summary).toBe("ZZ edited summary.");

    await page.getByLabel("Version label").fill("ZZ edited");
    await page.keyboard.press("ControlOrMeta+s");
    await expect(page.getByText("Saved v3; new drafts use it.")).toBeVisible();

    expect(m.creates).toHaveLength(1);
    const sent = m.creates[0];
    expect(sent.label).toBe("ZZ edited");
    expect(sent.activate).toBe(true);
    expect(sent.data.basics.summary).toBe("ZZ edited summary.");
    expect(sent.data.experience![0]).toMatchObject({ start: "2020-03", tech: ["Python", "Postgres"] });
    expect(sent.data.experience![0].end ?? null).toBeNull(); // blank = current role
    expect(sent.data.experience![0].highlights!.map((h) => h.id)).toEqual(["exp-zz-h1", "exp-zz-h2"]);
    // Unchanged fields go back as they were.
    expect(sent.data.education).toEqual(base.education);

    await expect(row(page, 3)).toContainText("Active");
    await expect(row(page, 3).getByTestId("drafts")).toHaveText("0");
    await expect(previewFrame(page, "cv-preview")).toContainText("v3");
    await expect(page.getByTestId("dirty")).toHaveCount(0);
  });

  test("edit: a 422 from the API shows on its field, and edits survive switching sections", async ({ page }) => {
    const m = await cvApi(page, {
      createReply: {
        status: 422,
        json: {
          detail: [
            { loc: ["body", "data", "basics", "email"], msg: "ZZ not an email" },
            { loc: ["body", "data"], msg: "Value error, highlight id 'x' used twice" },
          ],
        },
      },
    });
    await open(page);
    await page.getByRole("button", { name: "Edit active version" }).click();
    const ed = region(page);
    await field(ed, "Email").fill("zz-not-email");

    // Away and back: the edit is still there, and the nav shows it's unsaved.
    await page.locator('a[data-section="schedule"]').click();
    await expect(page.locator('a[data-section="cv"]').getByTestId("dirty")).toBeVisible();
    await page.locator('a[data-section="cv"]').click();
    await expect(field(ed, "Email")).toHaveValue("zz-not-email");

    await page.getByRole("button", { name: "Save as new version" }).click();
    await expect(ed.locator('[data-field="basics.email"]').getByRole("alert")).toHaveText("ZZ not an email");
    await expect(ed.getByRole("alert").filter({ hasText: "used twice" })).toHaveText("highlight id 'x' used twice");
    expect(m.creates).toHaveLength(1);

    // Editing the field clears its server error.
    await field(ed, "Email").fill("zz@example.invalid");
    await expect(ed.locator('[data-field="basics.email"]').getByRole("alert")).toHaveCount(0);

    page.once("dialog", (d) => void d.accept());
    await region(page).getByRole("button", { name: "Discard" }).click();
    await expect(region(page)).toHaveCount(0);
    await expect(previewFrame(page, "cv-preview")).toContainText("v2");
  });

  test("import and export JSON", async ({ page }) => {
    const m = await cvApi(page);
    await open(page);

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download v1 as JSON" }).click();
    const file = await download;
    expect(file.suggestedFilename()).toBe("master_cv.json");
    const exported = JSON.parse(readFileSync(await file.path(), "utf8"));
    expect(exported).toEqual(base);

    // Not JSON: nothing changes.
    const input = page.getByLabel("Import master_cv.json");
    await input.setInputFiles({ name: "broken.json", mimeType: "application/json", buffer: Buffer.from("{nope") });
    await expect(page.getByText(/Couldn't import broken\.json: Not valid JSON/)).toBeVisible();
    await input.setInputFiles({ name: "other.json", mimeType: "application/json", buffer: Buffer.from("[1]") });
    await expect(page.getByText(/no `basics` section/)).toBeVisible();
    await expect(region(page)).toHaveCount(0);

    // A real file (without the optional lists) opens for review against the active version.
    const incoming = structuredClone(base) as Partial<MasterCVData> & { basics: MasterCVData["basics"] };
    incoming.basics.name = "ZZ Imported Person";
    delete incoming.projects;
    delete incoming.certifications;
    await input.setInputFiles({
      name: "master_cv.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(incoming)),
    });
    await expect(page.getByTestId("cv-edit-state")).toContainText("Imported file, compared with v2");
    const changes = page.getByTestId("cv-edit-changes");
    await expect(changes.locator("li").filter({ hasText: "Contact › name" })).toContainText("ZZ Imported Person");
    await expect(page.getByLabel("Version label")).toHaveValue("Imported master_cv");
    await expect(page.locator('a[data-section="cv"]').getByTestId("dirty")).toBeVisible();

    await page.getByRole("checkbox", { name: "Make it the active version" }).uncheck();
    await page.getByRole("button", { name: "Save as new version" }).click();
    await expect(page.getByText("Saved v3.")).toBeVisible();
    expect(m.creates[0]).toMatchObject({ label: "Imported master_cv", activate: false });
    expect(m.creates[0].data.basics.name).toBe("ZZ Imported Person");
    expect(m.creates[0].data.projects).toEqual([]);
    await expect(row(page, 2)).toContainText("Active");
    await expect(row(page, 3)).not.toContainText("Active");
  });

  test("upload a PDF or Word CV: read, checked with notes, saved", async ({ page }) => {
    const m = await cvApi(page);
    const read = structuredClone(base);
    read.basics.name = "ZZ Read Person";
    read.experience[0].start = "";
    await page.route(/\/cv\/import$/, (route) =>
      route.request().postDataBuffer()?.includes(Buffer.from("zz-broken"))
        ? route.fulfill({ status: 422, json: detail("Upload the CV as a PDF or a Word (.docx) file.") })
        : route.fulfill({
            json: {
              data: read,
              warnings: ["Engineer at ZZ Corp: no start date found. Add it as YYYY-MM."],
              model: "zz-model",
              tokens: 150,
            },
          }),
    );
    await open(page);

    const input = page.getByLabel("Upload a CV as PDF or Word");
    await input.setInputFiles({ name: "zz.txt", mimeType: "text/plain", buffer: Buffer.from("zz-broken") });
    await expect(page.getByText(/Couldn't read zz\.txt: Upload the CV as a PDF/)).toBeVisible();
    await expect(region(page)).toHaveCount(0);

    await input.setInputFiles({ name: "zz-cv.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 zz") });
    await expect(page.getByTestId("cv-edit-state")).toContainText("Read from your file, compared with v2");
    await expect(page.getByTestId("cv-import-notes")).toContainText("no start date found");
    await expect(page.getByLabel("Version label")).toHaveValue("From zz-cv.pdf");

    // The missing start blocks saving until it's filled in.
    await page.getByRole("button", { name: "Save as new version" }).click();
    await expect(page.getByText(/Not saved: 1 field needs fixing/)).toBeVisible();
    expect(m.creates).toHaveLength(0);
    await field(group(page, "Role 1: ZZ Corp"), "Start").fill("2020-01");
    await page.getByRole("button", { name: "Save as new version" }).click();
    await expect(page.getByText("Saved v3; new drafts use it.")).toBeVisible();
    expect(m.creates[0].data.basics.name).toBe("ZZ Read Person");
    expect(m.creates[0].data.experience[0].start).toBe("2020-01");
  });

  test("no CV yet: import creates the first version", async ({ page }) => {
    const m = await cvApi(page, { empty: true });
    await open(page);
    await expect(page.getByText("No CV yet.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Edit active version" })).toBeDisabled();

    await page.getByLabel("Import master_cv.json").setInputFiles({
      name: "zz.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify({ id: "x", label: "old", data: base })),
    });
    await expect(page.getByTestId("cv-edit-state")).toContainText("compared with nothing · 0 changes");
    await page.getByRole("button", { name: "Save as new version" }).click();
    await expect(page.getByText("Saved v1; new drafts use it.")).toBeVisible();
    expect(m.creates[0].data).toEqual(base);
    await expect(row(page, 1)).toContainText("Active");
  });
});
