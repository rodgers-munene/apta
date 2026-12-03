import type { ReactNode } from "react";

/**
 * Just enough Markdown for the manual: headings, paragraphs, lists, tables, images, and
 * **bold**, `code` and [links](url) inside text. It builds React elements, never HTML
 * strings. Images written for GitHub (`../frontend/public/help/x.png`) are served from `/help/`.
 */

const IMAGE_DIR = "../frontend/public/help/";

export const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

function inline(text: string, key = ""): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = `${key}-${m.index}`;
    if (m[1] !== undefined) out.push(<strong key={k}>{inline(m[1], k)}</strong>);
    else if (m[2] !== undefined)
      out.push(
        <code key={k} className="rounded bg-bg-subtle px-1 font-mono text-[0.9em]">
          {m[2]}
        </code>,
      );
    else {
      const external = /^https?:/.test(m[4]);
      out.push(
        <a
          key={k}
          href={m[4]}
          className="text-accent underline"
          {...(external ? { target: "_blank", rel: "noreferrer" } : {})}
        >
          {inline(m[3], k)}
        </a>,
      );
    }
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const cells = (row: string) =>
  row
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());

export type Heading = { level: number; text: string; id: string };

/** The `##` headings, for a table of contents. */
export function headings(md: string): Heading[] {
  return md
    .split("\n")
    .map((l) => /^(#{2})\s+(.*)$/.exec(l))
    .filter((m): m is RegExpExecArray => !!m)
    .map((m) => ({ level: m[1].length, text: m[2], id: slug(m[2]) }));
}

export function Markdown({ source }: { source: string }) {
  const lines = source.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    const k = `b${i}`;
    if (!line.trim()) {
      i += 1;
      continue;
    }
    const h = /^(#{1,3})\s+(.*)$/.exec(line);
    if (h) {
      const level = h[1].length;
      const cls = ["mb-3 text-xl font-semibold", "mt-8 mb-2 text-lg font-semibold", "mt-5 mb-1.5 font-semibold"][
        level - 1
      ];
      const Tag = (["h1", "h2", "h3"] as const)[level - 1];
      blocks.push(
        <Tag key={k} id={slug(h[2])} className={`${cls} scroll-mt-4`}>
          {inline(h[2], k)}
        </Tag>,
      );
      i += 1;
      continue;
    }
    const img = /^!\[([^\]]*)\]\(([^)]+)\)$/.exec(line.trim());
    if (img) {
      const src = img[2].startsWith(IMAGE_DIR) ? `/help/${img[2].slice(IMAGE_DIR.length)}` : img[2];
      blocks.push(
        <figure key={k} className="my-4">
          {/* eslint-disable-next-line @next/next/no-img-element -- static screenshots, no resizing needed */}
          <img
            src={src}
            alt={img[1]}
            loading="lazy"
            className="max-h-[32rem] max-w-full rounded-lg border border-border shadow-sm"
          />
          <figcaption className="mt-1 text-xs text-fg-muted">{img[1]}</figcaption>
        </figure>,
      );
      i += 1;
      continue;
    }
    if (line.startsWith("|")) {
      const rows: string[] = [];
      while (i < lines.length && lines[i].startsWith("|")) rows.push(lines[i++]);
      const [head, , ...body] = rows;
      blocks.push(
        <table key={k} className="my-3 w-full border-collapse text-left">
          <thead>
            <tr>
              {cells(head).map((c, j) => (
                <th key={j} className="border-b border-border py-1 pr-3 font-medium">
                  {inline(c, `${k}h${j}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {body.map((r, n) => (
              <tr key={n}>
                {cells(r).map((c, j) => (
                  <td key={j} className="border-b border-border py-1 pr-3 align-top">
                    {inline(c, `${k}r${n}c${j}`)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>,
      );
      continue;
    }
    const bullet = /^[-*]\s+/;
    const numbered = /^\d+\.\s+/;
    if (bullet.test(line) || numbered.test(line)) {
      const re = bullet.test(line) ? bullet : numbered;
      const items: string[] = [];
      while (i < lines.length && (re.test(lines[i]) || /^\s{2,}\S/.test(lines[i]))) {
        if (re.test(lines[i])) items.push(lines[i].replace(re, ""));
        else items[items.length - 1] += ` ${lines[i].trim()}`; // a wrapped item
        i += 1;
      }
      const List = re === bullet ? "ul" : "ol";
      blocks.push(
        <List key={k} className={`my-2 grid gap-1 pl-5 ${re === bullet ? "list-disc" : "list-decimal"}`}>
          {items.map((t, n) => (
            <li key={n}>{inline(t, `${k}i${n}`)}</li>
          ))}
        </List>,
      );
      continue;
    }
    const para = [lines[i++]];
    while (i < lines.length && lines[i].trim() && !/^(#|\||!\[|[-*]\s|\d+\.\s)/.test(lines[i])) para.push(lines[i++]);
    blocks.push(
      <p key={k} className="my-2">
        {inline(para.join(" "), k)}
      </p>,
    );
  }
  return <>{blocks}</>;
}
