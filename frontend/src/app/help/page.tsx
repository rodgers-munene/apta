import { readFileSync } from "node:fs";
import { join } from "node:path";

import type { Metadata } from "next";

import { headings, Markdown } from "@/lib/markdown";

// The manual is read when the page is built: a copy of docs/MANUAL.md (`pnpm manual`).
export const dynamic = "force-static";
export const metadata: Metadata = { title: "Apta" };

const manual = () => readFileSync(join(process.cwd(), "src/content/manual.md"), "utf8");

export default function HelpPage() {
  const md = manual();
  return (
    <div className="h-full overflow-auto">
      <article className="mx-auto max-w-2xl px-4 py-6 text-sm leading-relaxed" data-testid="manual">
        <nav aria-label="Contents" className="mb-6 rounded border border-border p-3">
          <p className="mb-1 text-xs font-semibold text-fg-muted uppercase">Contents</p>
          <ul className="grid">
            {headings(md).map((h) => (
              <li key={h.id}>
                <a href={`#${h.id}`} className="touch flex items-center text-accent hover:underline sm:min-h-0">
                  {h.text}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <Markdown source={md} />
      </article>
    </div>
  );
}
