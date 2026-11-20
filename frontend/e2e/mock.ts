import type { Page, Route } from "@playwright/test";

import { API } from "./fixtures";

export type Reply = { status?: number; json?: unknown; body?: string; abort?: boolean; delayMs?: number };
export type Handler = (route: Route) => Reply | undefined;

export const detail = (msg: string) => ({ detail: msg });

/** Answer API calls from `routes` ("GET /jobs/{id}" → reply); anything else 404s. */
export async function mockApi(page: Page, routes: Record<string, Reply | Handler>) {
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
        headers: { "access-control-allow-origin": "*" },
        body: reply.body ?? JSON.stringify(reply.json ?? null),
      });
    },
  );
}
