// Small LCS diff for comparing two revisions of a draft: lists of bullets, and
// the words of one bullet or paragraph. Inputs are a few hundred items at most,
// so the O(n·m) table is fine.

export type Op<T> = { op: "eq" | "add" | "del"; value: T };

export function diff<T>(a: readonly T[], b: readonly T[], eq: (x: T, y: T) => boolean = Object.is): Op<T>[] {
  const n = a.length;
  const m = b.length;
  // lcs[i][j] = length of the LCS of a[i:] and b[j:]
  const lcs = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i][j] = eq(a[i], b[j]) ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: Op<T>[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (eq(a[i], b[j])) {
      out.push({ op: "eq", value: b[j] });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ op: "del", value: a[i++] });
    } else {
      out.push({ op: "add", value: b[j++] });
    }
  }
  while (i < n) out.push({ op: "del", value: a[i++] });
  while (j < m) out.push({ op: "add", value: b[j++] });
  return out;
}

/** Word-level diff of two strings; whitespace is kept so the pieces join back up. */
export function diffWords(a: string, b: string): Op<string>[] {
  const tokens = (s: string) => s.split(/(\s+)/).filter(Boolean);
  const merged: Op<string>[] = [];
  for (const o of diff(tokens(a), tokens(b))) {
    const last = merged[merged.length - 1];
    // Whitespace between two changed words stays inside the change.
    if (last && last.op === o.op) last.value += o.value;
    else merged.push({ ...o });
  }
  return merged;
}

export type ListChange<T> =
  { op: "eq"; value: T } | { op: "add"; value: T } | { op: "del"; value: T } | { op: "change"; before: T; after: T };

/**
 * Diff two lists, pairing a removed item with the added item next to it as a
 * "change" (a reworded bullet) instead of a delete plus an insert.
 */
export function diffList<T>(a: readonly T[], b: readonly T[], eq?: (x: T, y: T) => boolean): ListChange<T>[] {
  const ops = diff(a, b, eq);
  const out: ListChange<T>[] = [];
  for (let k = 0; k < ops.length;) {
    if (ops[k].op === "eq") {
      out.push(ops[k++] as ListChange<T>);
      continue;
    }
    const dels: T[] = [];
    const adds: T[] = [];
    while (k < ops.length && ops[k].op !== "eq") (ops[k].op === "del" ? dels : adds).push(ops[k++].value);
    const paired = Math.min(dels.length, adds.length);
    for (let p = 0; p < paired; p++) out.push({ op: "change", before: dels[p], after: adds[p] });
    dels.slice(paired).forEach((value) => out.push({ op: "del", value }));
    adds.slice(paired).forEach((value) => out.push({ op: "add", value }));
  }
  return out;
}

/** Share of words two strings have in common (0–1), by LCS: 2·common / (words in a + words in b). */
export function similarity(a: string, b: string): number {
  const wa = a.split(/\s+/).filter(Boolean);
  const wb = b.split(/\s+/).filter(Boolean);
  if (!wa.length && !wb.length) return 1;
  const common = diff(wa, wb).filter((o) => o.op === "eq").length;
  return (2 * common) / (wa.length + wb.length);
}
