// Split text into plain and keyword segments for highlighting.
// Matching is case-insensitive and on whole words: "Go" doesn't match "Google",
// and "C++" or "Node.js" match as written.

export type Segment = { text: string; kind?: string; keyword?: string };

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** `groups` maps a kind (e.g. "matched") to its keywords. Longer keywords win over shorter overlaps. */
export function highlight(text: string, groups: Record<string, string[]>): Segment[] {
  const byKey = new Map<string, { kind: string; keyword: string }>();
  for (const [kind, keywords] of Object.entries(groups)) {
    for (const k of keywords) {
      const norm = k.trim().replace(/\s+/g, " ").toLowerCase();
      if (norm && !byKey.has(norm)) byKey.set(norm, { kind, keyword: k.trim() });
    }
  }
  if (byKey.size === 0) return [{ text }];
  const alternatives = [...byKey.keys()]
    .sort((a, b) => b.length - a.length)
    .map((k) => escape(k).replace(/ /g, "\\s+"));
  const re = new RegExp(`(?<![\\p{L}\\p{N}])(?:${alternatives.join("|")})(?![\\p{L}\\p{N}])`, "giu");

  const out: Segment[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index > last) out.push({ text: text.slice(last, m.index) });
    const hit = byKey.get(m[0].replace(/\s+/g, " ").toLowerCase());
    out.push({ text: m[0], kind: hit?.kind, keyword: hit?.keyword });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out;
}

/** How often each keyword occurs in the text (keys as given). */
export function countKeywords(text: string, keywords: string[]): Record<string, number> {
  const counts: Record<string, number> = Object.fromEntries(keywords.map((k) => [k.trim(), 0]));
  for (const seg of highlight(text, { k: keywords })) if (seg.keyword) counts[seg.keyword] += 1;
  return counts;
}
