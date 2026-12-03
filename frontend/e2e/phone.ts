import { expect, type Page } from "@playwright/test";

/** Checks that a screen works on a phone. Shared by the phone and Help specs. */

export const PHONE = { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true };

/** Controls smaller than 44 × 44 px. A checkbox counts by its label; links inside text are exempt. */
export async function smallTargets(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const small: string[] = [];
    const sel = "button, a[href], select, input, textarea, summary, [role=tab]";
    for (const el of Array.from(document.querySelectorAll<HTMLElement>(sel))) {
      if (el.closest("p, li > span, [data-inline-links]") && el.tagName === "A") continue;
      if (el instanceof HTMLInputElement && el.type === "hidden") continue;
      let target: HTMLElement = el;
      if (el instanceof HTMLInputElement && ["checkbox", "radio", "file"].includes(el.type)) {
        if (el.type === "file") continue; // a file input sits behind its own button
        target = el.closest("label") ?? el;
      }
      const r = target.getBoundingClientRect();
      const style = getComputedStyle(target);
      if (r.width === 0 || r.height === 0 || style.visibility === "hidden") continue;
      if (r.height < 43.5 || r.width < 43.5) {
        const name =
          (el.getAttribute("aria-label") ?? el.textContent ?? el.tagName).trim().slice(0, 40) ||
          `${el.getAttribute("type") ?? ""} in ${el.closest("[data-field]")?.getAttribute("data-field") ?? "?"}`;
        small.push(`${el.tagName.toLowerCase()} "${name}" ${Math.round(r.width)}×${Math.round(r.height)}`);
      }
    }
    return small;
  });
}

/** Elements that make the page, or a box not meant to scroll sideways, wider than the screen. */
export async function overflow(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const doc = document.documentElement;
    if (doc.scrollWidth > window.innerWidth) out.push(`page ${doc.scrollWidth}px wide`);
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("body *"))) {
      const ox = getComputedStyle(el).overflowX;
      if ((ox === "auto" || ox === "scroll") && el.scrollWidth > el.clientWidth + 1 && !el.closest("[data-scroll-x]")) {
        // Name the widest thing inside, which is what needs fixing.
        const right = el.getBoundingClientRect().right;
        const wide = Array.from(el.querySelectorAll<HTMLElement>("*")).filter(
          (c) => c.getBoundingClientRect().right > right + 1 && c.children.length === 0,
        )[0];
        const where = wide?.closest("[data-field], [data-testid]");
        const at = where ? ` in ${where.getAttribute("data-field") ?? where.getAttribute("data-testid")}` : "";
        const what = wide
          ? `${wide.tagName.toLowerCase()} "${(wide.textContent ?? "").trim().slice(0, 30)}"${at}`
          : "?";
        out.push(`${el.tagName.toLowerCase()}.${el.className.toString().slice(0, 40)} scrolls sideways: ${what}`);
      }
    }
    return out;
  });
}

export async function fits(page: Page, what: string) {
  expect(await overflow(page), `${what}: too wide`).toEqual([]);
  expect(await smallTargets(page), `${what}: targets under 44 px`).toEqual([]);
}
