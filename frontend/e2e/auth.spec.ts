import { expect, test } from "@playwright/test";

import { API } from "./fixtures";
import { detail, ME, mockApi } from "./mock";

/**
 * Signing in, with the API mocked (no backend, no Google). The real round trip
 * through Google is checked by hand; backend/tests/test_auth.py covers the API side.
 */

const signedOut = { status: 401, json: detail("Not signed in") };

test("signed out, any page goes to /signin", async ({ page }) => {
  await mockApi(page, { "GET /auth/me": signedOut, "GET /jobs": signedOut });
  await page.goto("/");
  await expect(page).toHaveURL(/\/signin$/);
  await expect(page.getByRole("heading", { name: "Sign in to Apta" })).toBeVisible();
  await expect(page.getByTestId("google-sign-in")).toHaveAttribute("href", `${API}/auth/google/login`);
});

test("the sign-in page says why the last attempt failed", async ({ page }) => {
  await mockApi(page, {});
  await page.goto("/signin?error=not_invited");
  await expect(page.getByRole("alert").filter({ hasText: "isn't invited to Apta" })).toBeVisible();
  // No user menu here, and nothing asked the API who is signed in.
  await expect(page.getByTestId("signed-in-as")).toHaveCount(0);
});

test("signed in, the header shows who; signing out ends the session", async ({ page }) => {
  let loggedOut = false;
  await mockApi(page, {
    "GET /jobs": { json: { items: [], total: 0, limit: 50, offset: 0 } },
    "POST /auth/logout": () => {
      loggedOut = true;
      return { status: 204, body: "" };
    },
  });
  await page.goto("/");
  await expect(page.getByTestId("signed-in-as")).toHaveText(ME.name);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/signin$/);
  expect(loggedOut).toBe(true);
});
