/**
 * Maintains the locale dictionaries in `src/i18n/locales`.
 *
 *   node scripts/i18n/sync.mjs check            report sources without a translation
 *   node scripts/i18n/sync.mjs export <dir>     write untranslated sources as batch files
 *   node scripts/i18n/sync.mjs merge <dir>      validate translated batches and merge them
 *   node scripts/i18n/sync.mjs prune            remove translations of text that no longer exists
 *
 * A translated batch is JSON: `{ "<id>": [en, id, ja, ko, th] }`.
 */
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { fileURLToPath } from "node:url";
import { collectSources, placeholdersOf } from "./catalog.mjs";
import { HAN } from "./extract.mjs";

export const LOCALES = ["en-US", "id-ID", "ja-JP", "ko-KR", "th-TH"];
const here = fileURLToPath(new URL(".", import.meta.url));
const localeDirectory = join(here, "../../src/i18n/locales");
const BATCH_SIZE = 200;
const SHARED_KANJI_LENGTH = 12;
/** Scripts each locale's own text must contain, where the source has Han text. */
const HANGUL = /[가-힣]/;
const THAI = /[฀-๿]/;

const localePath = (locale) => join(localeDirectory, `${locale}.json`);
export const readLocale = (locale) =>
  JSON.parse(readFileSync(localePath(locale), "utf8"));
function writeLocale(locale, table) {
  const keys = Object.keys(table).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  const lines = keys.map(
    (key) => `${JSON.stringify(key)}: ${JSON.stringify(table[key])}`,
  );
  writeFileSync(localePath(locale), `{\n${lines.join(",\n")}\n}\n`);
}

/** Every source that needs a translation, including runtime-only strings. */
export async function requiredSources() {
  const sources = await collectSources();
  const extras = JSON.parse(
    readFileSync(join(here, "extra-sources.json"), "utf8"),
  );
  for (const key of extras)
    if (!sources.has(key))
      sources.set(key, {
        kind: HAN.test(key) ? "phrase" : "latin",
        origin: "runtime",
        files: [],
      });
  return sources;
}

/** Returns a reason when `target` is not an acceptable translation. */
export function validateTranslation(source, target, locale, kind) {
  if (typeof target !== "string" || !target.trim()) return "empty";
  if (placeholdersOf(source) !== placeholdersOf(target))
    return "placeholders differ";
  if (/[{}]/.test(target.replace(/\{\d+\}/g, ""))) return "stray brace";
  if (locale !== "ja-JP" && HAN.test(target)) return "contains Han text";
  if (locale === "ko-KR" && /[぀-ヿ฀-๿]/.test(target)) return "wrong script";
  if (locale === "th-TH" && (HANGUL.test(target) || /[぀-ヿ]/.test(target)))
    return "wrong script";
  if (locale === "ja-JP" && (HANGUL.test(target) || THAI.test(target)))
    return "wrong script";
  if (
    (locale === "en-US" || locale === "id-ID") &&
    /[぀-ヿ฀-๿가-힣]/.test(target)
  )
    return "wrong script";
  if (kind === "latin") return "";
  // Short Japanese labels are often written with the same characters.
  const sharedKanji =
    locale === "ja-JP" && source.length <= SHARED_KANJI_LENGTH;
  if (target === source && !sharedKanji) return "unchanged";
  return "";
}

function missingByLocale(sources, tables) {
  const missing = new Map();
  for (const [key, entry] of sources) {
    const locales = LOCALES.filter((locale) => {
      // English interface copy needs no English translation.
      if (entry.kind === "latin" && locale === "en-US") return false;
      return (
        validateTranslation(key, tables[locale][key], locale, entry.kind) !== ""
      );
    });
    if (locales.length) missing.set(key, locales);
  }
  return missing;
}

const command = process.argv[2];
const directory = process.argv[3];
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const sources = await requiredSources();
  const tables = Object.fromEntries(
    LOCALES.map((locale) => [locale, readLocale(locale)]),
  );
  const missing = missingByLocale(sources, tables);

  if (command === "check") {
    const perLocale = Object.fromEntries(
      LOCALES.map((locale) => [
        locale,
        [...missing.values()].filter((l) => l.includes(locale)).length,
      ]),
    );
    console.log(
      JSON.stringify(
        { sources: sources.size, missing: missing.size, perLocale },
        null,
        2,
      ),
    );
    if (missing.size && process.argv.includes("--list"))
      for (const [key, locales] of missing)
        console.log(`${locales.join(",")}\t${key}`);
    process.exitCode = missing.size ? 1 : 0;
  } else if (command === "export") {
    mkdirSync(join(directory, "in"), { recursive: true });
    mkdirSync(join(directory, "out"), { recursive: true });
    const rows = [...missing.keys()]
      .map((key) => ({ key, entry: sources.get(key) }))
      .sort(
        (a, b) =>
          a.entry.origin.localeCompare(b.entry.origin) ||
          (a.entry.files[0] || "").localeCompare(b.entry.files[0] || "") ||
          a.key.localeCompare(b.key, "zh"),
      );
    const index = {};
    let batches = 0;
    for (let start = 0; start < rows.length; start += BATCH_SIZE) {
      const name = `batch-${String(batches++).padStart(3, "0")}`;
      const lines = rows
        .slice(start, start + BATCH_SIZE)
        .map(({ key, entry }, offset) => {
          const id = String(start + offset);
          index[id] = key;
          const row = {
            i: id,
            s: key,
            w: `${entry.origin} ${basename(entry.files[0] || "")}`.trim(),
          };
          if (entry.kind === "latin") row.k = "english-source";
          const english = tables["en-US"][key];
          if (english) row.e = english;
          return JSON.stringify(row);
        });
      writeFileSync(
        join(directory, "in", `${name}.jsonl`),
        `${lines.join("\n")}\n`,
      );
    }
    writeFileSync(join(directory, "index.json"), JSON.stringify(index));
    console.log(JSON.stringify({ entries: rows.length, batches }));
  } else if (command === "merge") {
    const index = JSON.parse(
      readFileSync(join(directory, "index.json"), "utf8"),
    );
    const rejected = [];
    let merged = 0;
    for (const file of readdirSync(join(directory, "out"))
      .filter((name) => name.endsWith(".json"))
      .sort()) {
      let batch;
      try {
        batch = JSON.parse(readFileSync(join(directory, "out", file), "utf8"));
      } catch (error) {
        rejected.push({ file, reason: `invalid JSON: ${error.message}` });
        continue;
      }
      for (const [id, values] of Object.entries(batch)) {
        const key = index[id];
        const entry = sources.get(key);
        if (!key || !entry || !Array.isArray(values)) {
          rejected.push({ file, id, reason: "unknown id" });
          continue;
        }
        LOCALES.forEach((locale, position) => {
          if (!(missing.get(key) || []).includes(locale)) return;
          const target =
            typeof values[position] === "string"
              ? values[position].trim()
              : values[position];
          let reason = validateTranslation(key, target, locale, entry.kind);
          if (reason)
            rejected.push({ file, id, locale, reason, source: key, target });
          else {
            tables[locale][key] = target;
            merged += 1;
          }
        });
      }
    }
    for (const locale of LOCALES) writeLocale(locale, tables[locale]);
    writeFileSync(
      join(directory, "rejected.json"),
      JSON.stringify(rejected, null, 1),
    );
    console.log(JSON.stringify({ merged, rejected: rejected.length }));
  } else if (command === "prune") {
    // Drop translations whose source text no longer exists.
    let removed = 0;
    for (const locale of LOCALES) {
      for (const key of Object.keys(tables[locale])) {
        if (sources.has(key)) continue;
        delete tables[locale][key];
        removed += 1;
      }
      writeLocale(locale, tables[locale]);
    }
    console.log(JSON.stringify({ removed }));
  } else {
    console.error(
      "usage: sync.mjs check [--list] | export <dir> | merge <dir> | prune",
    );
    process.exitCode = 2;
  }
}
