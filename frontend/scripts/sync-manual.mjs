// Copies docs/MANUAL.md into the web app, which builds without the rest of the repo.
// Run after editing the manual: `pnpm manual`. e2e/help.spec.ts fails if the copy is stale.
import { copyFileSync } from "node:fs";

copyFileSync(new URL("../../docs/MANUAL.md", import.meta.url), new URL("../src/content/manual.md", import.meta.url));
console.log("Copied docs/MANUAL.md to src/content/manual.md");
