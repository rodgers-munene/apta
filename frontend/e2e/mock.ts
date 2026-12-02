import type { Page, Route } from "@playwright/test";

import { API } from "./fixtures";

export type Reply = { status?: number; json?: unknown; body?: string; abort?: boolean; delayMs?: number };
export type Handler = (route: Route) => Reply | undefined;

export const detail = (msg: string) => ({ detail: msg });

/** The signed-in user every mocked page sees, unless a test mocks GET /auth/me itself. */
export const ME = {
  id: "00000000-0000-4000-8000-00000000a001",
  email: "zz.tester@example.com",
  name: "ZZ Tester",
  is_admin: true,
  created_at: "2026-01-01T12:00:00Z",
  last_login_at: "2026-01-01T12:00:00Z",
};

/** Answer API calls from `routes` ("GET /jobs/{id}" → reply); anything else 404s. */
export async function mockApi(page: Page, overrides: Record<string, Reply | Handler>) {
  const routes: Record<string, Reply | Handler> = { "GET /auth/me": { json: ME }, ...overrides };
  const origin = new URL(API).origin;
  await page.route(
    (url) => url.origin === origin,
    async (route) => {
      const req = route.request();
      const key = `${req.method()} ${new URL(req.url()).pathname}`;
      const r = routes[key];
      const reply: Reply = (typeof r === "function" ? r(route) : r) ?? {
        status: 404,
        json: detail(`${key} not mocked`),
      };
      if (reply.delayMs) await new Promise((res) => setTimeout(res, reply.delayMs));
      if (reply.abort) return route.abort("connectionrefused");
      await route.fulfill({
        status: reply.status ?? 200,
        contentType: reply.body !== undefined ? "text/html" : "application/json",
        // Calls carry the session cookie (credentials: "include"), so "*" isn't allowed.
        headers: {
          "access-control-allow-origin": req.headers()["origin"] ?? "*",
          "access-control-allow-credentials": "true",
        },
        body: reply.body ?? JSON.stringify(reply.json ?? null),
      });
    },
  );
}
