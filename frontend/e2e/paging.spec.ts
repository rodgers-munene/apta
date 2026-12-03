import { expect, test, type Page } from "@playwright/test";

import { application, fakeApplications } from "./applicationsFixture";
import { cv, job, listItem } from "./fixtures";
import { mockApi, type Handler } from "./mock";

/**
 * Pages in the queue and the Applications list: 50 a page, the page in the URL, [ and ] to
 * move, back to page 1 when the filters change. The review screen's [ and ] carry on onto
 * the next page of the queue. Every API call is mocked with made-up "ZZ" jobs.
 */

const id = (n: number, kind = "f") => `00000000-0000-4000-8000-${kind}${String(n).padStart(11, "0")}`;
const JOBS = Array.from({ length: 120 }, (_, i) =>
  listItem(job({ id: id(i + 1), title: `ZZ Paging Engineer ${i + 1}`, company: "ZZ Paging Co" })),
);

/** GET /jobs that pages like the API (limit/offset) and filters by q. */
const jobsApi: Handler = (route) => {
  const sp = new URL(route.request().url()).searchParams;
  const q = sp.get("q");
  const all = q ? JOBS.filter((j) => j.title.includes(q)) : JOBS;
  const limit = Number(sp.get("limit") ?? 50);
  const offset = Number(sp.get("offset") ?? 0);
  return { json: { items: all.slice(offset, offset + limit), total: all.length, limit, offset } };
};

async function hydrated(page: Page) {
  await page.waitForSelector("[data-job-id]");
  await page.waitForTimeout(800);
}

test.afterEach(async ({ page }, info) => {
  if (info.status !== info.expectedStatus || page.url() === "about:blank") return;
  await expect(page).toHaveTitle("Apta");
});

test("the queue shows 50 jobs a page, with the page in the URL", async ({ page }) => {
  await mockApi(page, { "GET /jobs": jobsApi, "GET /cv/active": { json: cv } });
  await page.goto("/");
  await hydrated(page);
  const rows = page.locator("tr[data-job-id]");
  await expect(rows).toHaveCount(50);
  await expect(page.getByText("1–50 of 120")).toBeVisible();
  const pager = page.getByRole("navigation", { name: "Pages" });
  await expect(pager.getByText("Page 1 of 3")).toBeVisible();
  await expect(pager.getByRole("button", { name: /Previous/ })).toBeDisabled();

  await pager.getByRole("button", { name: /Next/ }).click();
  await expect(page).toHaveURL(/[?&]page=2$/);
  await expect(page.getByText("51–100 of 120")).toBeVisible();
  await expect(rows.first()).toContainText("ZZ Paging Engineer 51");

  await page.keyboard.press("]");
  await expect(page.getByText("101–120 of 120")).toBeVisible();
  await expect(rows).toHaveCount(20);
  await expect(pager.getByRole("button", { name: /Next/ })).toBeDisabled();
  await page.keyboard.press("]"); // no page 4
  await expect(page).toHaveURL(/[?&]page=3$/);

  // A reload keeps the page; [ goes back one.
  await page.reload();
  await hydrated(page);
  await expect(rows.first()).toContainText("ZZ Paging Engineer 101");
  await page.keyboard.press("[");
  await expect(page.getByText("51–100 of 120")).toBeVisible();

  // New filters start again at page 1.
  await page.getByPlaceholder(/Search/).fill("Engineer 1");
  await expect(page).not.toHaveURL(/page=/);
  await expect(page.getByText("32 jobs")).toBeVisible(); // 1, 10–19 and 100–120
});

test("a page past the end goes to the last page; one page needs no pager", async ({ page }) => {
  await mockApi(page, { "GET /jobs": jobsApi, "GET /cv/active": { json: cv } });
  await page.goto("/?page=9");
  await expect(page).toHaveURL(/[?&]page=3$/);
  await expect(page.getByText("101–120 of 120")).toBeVisible();

  await page.goto("/?q=Engineer+12");
  await hydrated(page);
  await expect(page.getByText("2 jobs")).toBeVisible(); // 12 and 120
  await expect(page.getByRole("navigation", { name: "Pages" })).toHaveCount(0);
});

test("on the review screen, ] past the last job on a page opens the first on the next", async ({ page }) => {
  const at50 = JOBS[49],
    at51 = JOBS[50];
  await mockApi(page, {
    "GET /jobs": jobsApi,
    "GET /cv/active": { json: cv },
    [`GET /jobs/${at50.id}`]: { json: job({ id: at50.id, title: at50.title, company: at50.company }) },
    [`GET /jobs/${at51.id}`]: { json: job({ id: at51.id, title: at51.title, company: at51.company }) },
    [`GET /jobs/${at50.id}/drafts`]: { json: [] },
    [`GET /jobs/${at51.id}/drafts`]: { json: [] },
  });
  await page.goto("/");
  await hydrated(page);
  await page.goto(`/jobs/${at50.id}`); // the queue just shown is remembered for [ and ]
  await expect(page).toHaveURL(new RegExp(`/jobs/${at50.id}$`));
  await expect(page.getByRole("heading", { name: at50.title })).toBeVisible();
  await page.waitForTimeout(800);

  await page.keyboard.press("]");
  await expect(page).toHaveURL(new RegExp(`/jobs/${at51.id}$`));
  await expect(page.getByRole("heading", { name: at51.title })).toBeVisible();
  await page.waitForTimeout(500);

  // Back to the queue lands on page 2, where that job is.
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/[?&]page=2$/);
  await expect(page.locator(`tr[data-job-id="${at51.id}"]`)).toBeVisible();
});

test("Applications show 50 a page", async ({ page }) => {
  const apps = Array.from({ length: 70 }, (_, i) =>
    application({ id: id(i + 1, "a"), title: `ZZ Paging Application ${i + 1}` }),
  );
  const fake = fakeApplications(apps);
  await mockApi(page, fake.routes);
  await page.goto("/applications");
  await page.waitForSelector("[data-application-id]");
  await page.waitForTimeout(800);
  await expect(page.locator("tr[data-application-id]")).toHaveCount(50);
  await expect(page.getByText("1–50 of 70")).toBeVisible();
  await page.keyboard.press("]");
  await expect(page).toHaveURL(/\/applications\?page=2$/);
  await expect(page.locator("tr[data-application-id]")).toHaveCount(20);
  await expect(page.getByText("51–70 of 70")).toBeVisible();
});
