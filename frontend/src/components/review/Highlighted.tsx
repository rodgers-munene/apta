import { cn } from "@/components/ui";
import { highlight } from "@/lib/highlight";

export const KEYWORD_STYLES: Record<string, string> = {
  matched: "rounded-sm bg-ok/15 text-fg underline decoration-ok/60 underline-offset-2",
  missing: "rounded-sm bg-danger/10 text-fg underline decoration-dashed decoration-danger/70 underline-offset-2",
};

/** Text with keywords marked: `groups` maps a style ("matched", "missing") to keywords. */
export function Highlighted({ text, groups }: { text: string; groups: Record<string, string[]> }) {
  return (
    <>
      {highlight(text, groups).map((seg, i) =>
        seg.kind ? (
          <mark
            key={i}
            data-kind={seg.kind}
            title={`${seg.kind} keyword: ${seg.keyword}`}
            className={cn("px-px", KEYWORD_STYLES[seg.kind])}
          >
            {seg.text}
          </mark>
        ) : (
          <span key={i}>{seg.text}</span>
        ),
      )}
    </>
  );
}
