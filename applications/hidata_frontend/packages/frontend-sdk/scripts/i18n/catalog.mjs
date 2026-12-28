/**
 * Builds the full list of source strings the localization runtime must cover:
 * frontend interface copy plus the user-facing messages the backends return.
 */
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { extractSources, frontendRoot } from "./extract.mjs";

const repoRoot = join(frontendRoot, "..", "..");
const backendExtractor = fileURLToPath(
  new URL("./extract_backend.py", import.meta.url),
);

/** `=messages` keeps only raised errors and message fields; `=all` keeps every string. */
const BACKEND_ROOTS = [
  "applications/hidata_backend/hidata_common_backend/src=messages",
  "applications/hidata_backend/hidata_common_backend/src/config=all",
  "applications/hidata_backend/hidata_common_backend/src/utils/generation_error.py=all",
  "applications/hidata_backend/hidata_common_backend/src/utils/provider_failure_diagnostics.py=all",
  "applications/hidata_backend/hidata_canvas_backend/src=messages",
  "applications/hidata_backend/hidata_manage_backend/src=messages",
  "applications/hidata_backend/shared=messages",
  "applications/hidata_aiend/src=messages",
];

export function extractBackendSources() {
  const output = execFileSync(
    process.env.PYTHON || "python3",
    ["-I", backendExtractor, repoRoot, ...BACKEND_ROOTS],
    { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 },
  );
  return new Map(Object.entries(JSON.parse(output)));
}

/** Public editorial data is rendered after the application has mounted. */
export function extractMaterialCatalog(catalog, file) {
  const sources = new Map();
  const add = (source) => {
    if (typeof source !== "string" || !/[㐀-鿿]/.test(source)) return;
    sources.set(source, {
      kind: /\{\d+\}/.test(source) ? "pattern" : "phrase",
      origin: "common-public-catalog",
      files: [file],
    });
  };
  for (const row of catalog.items || []) {
    const title = String(row.title || "");
    const base = title.replace(/\s+\d+$/, "");
    add(base);
    if (title !== base) add(`${base} {0}`);
    add(row.category);
    for (const tag of row.tags || []) add(tag);
    if (row.description)
      add(
        row.description.startsWith(base) && base
          ? `{0}${row.description.slice(base.length)}`
          : row.description,
      );
    // Identifiers, author handles, URLs and model prompts are not UI copy.
  }
  return sources;
}

/** Map<source, { kind: "phrase" | "pattern" | "latin", origin, files }>. */
export async function collectSources({ backend = true } = {}) {
  const sources = new Map();
  for (const [key, entry] of await extractSources())
    sources.set(key, {
      kind: entry.kind,
      origin: entry.apps.join(","),
      files: entry.files,
    });
  for (const group of ["pre", "team"]) {
    const file = `hidata_common_frontend/public/materials/${group}/catalog.json`;
    const catalog = JSON.parse(readFileSync(join(frontendRoot, file), "utf8"));
    for (const [key, entry] of extractMaterialCatalog(catalog, file))
      if (!sources.has(key)) sources.set(key, entry);
  }
  if (backend) {
    for (const [key, entry] of extractBackendSources())
      if (!sources.has(key))
        sources.set(key, {
          kind: entry.kind,
          origin: "backend",
          files: entry.files,
        });
  }
  return sources;
}

export const placeholdersOf = (value) =>
  (value.match(/\{\d+\}/g) || []).sort().join("");

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const sources = await collectSources();
  const counts = {};
  let characters = 0;
  for (const [key, entry] of sources) {
    counts[entry.kind] = (counts[entry.kind] || 0) + 1;
    counts[`origin:${entry.origin === "backend" ? "backend" : "frontend"}`] =
      (counts[
        `origin:${entry.origin === "backend" ? "backend" : "frontend"}`
      ] || 0) + 1;
    characters += key.length;
  }
  console.log(
    JSON.stringify({ total: sources.size, characters, ...counts }, null, 2),
  );
}
