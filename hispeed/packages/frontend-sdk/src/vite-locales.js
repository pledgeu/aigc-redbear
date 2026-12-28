/**
 * Build one initial dictionary per locale and application. Keep all templates,
 * short labels and phrases whose prefix occurs in this UI. Additional catalog
 * entries (including dynamic API strings) remain available on first use.
 */
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const sdk = dirname(fileURLToPath(import.meta.url));
const prefixLength = 6;
const virtual = "\0hidata-locales/";

function collectText(root, add) {
  for (const item of readdirSync(root, { withFileTypes: true })) {
    const path = join(root, item.name);
    if (item.isDirectory()) {
      if (path !== join(sdk, "i18n")) collectText(path, add);
    } else if (
      item.isFile() &&
      /\.(?:[cm]?[jt]sx?|vue|html)$/.test(item.name)
    ) {
      add(readFileSync(path, "utf8"));
    }
  }
}

export function splitDictionary(table, source) {
  const primary = Object.create(null);
  const deferred = Object.create(null);
  // Walk source once instead of scanning the entire site for each phrase.
  const prefixes = new Set(
    Object.keys(table)
      .filter((key) => key.length > prefixLength && !/\{\d+\}/.test(key))
      .map((key) => key.slice(0, prefixLength)),
  );
  for (let i = 0; i + prefixLength <= source.length; i++)
    prefixes.delete(source.slice(i, i + prefixLength));
  for (const [phrase, target] of Object.entries(table)) {
    const prefix = phrase.slice(0, prefixLength);
    if (
      phrase.length <= prefixLength ||
      /\{\d+\}/.test(phrase) ||
      !prefixes.has(prefix)
    ) {
      primary[phrase] = target;
    } else {
      deferred[phrase] = target;
    }
  }
  return { primary, deferred, prefixes: [...prefixes], prefixLength };
}

export function scopedLocales(filter = (table) => table) {
  let source = "";
  const tables = new Map();
  return {
    name: "hidata-scoped-locales",
    apply: "build",
    enforce: "pre",
    configResolved(config) {
      const text = [readFileSync(join(config.root, "index.html"), "utf8")];
      for (const root of [join(config.root, "src"), sdk]) {
        collectText(root, (value) => text.push(value));
      }
      source = text.join("\n").replace(/\s+/g, " ");
    },
    buildStart() {
      tables.clear();
    },
    resolveId(id, importer) {
      const locale = /^\.\/i18n\/locales\/([a-z]{2}-[A-Z]{2})\.json$/.exec(
        id,
      )?.[1];
      if (
        locale &&
        importer &&
        resolve(importer) === join(sdk, "localization.ts")
      )
        return virtual + locale + ".js";
      if (id === "./extra.js" && importer?.startsWith(virtual))
        return importer.replace(/\.js$/, "-extra.js");
    },
    load(id) {
      if (!id.startsWith(virtual)) return;
      const locale = id.slice(virtual.length).split(/-extra\.js$|\.js$/)[0];
      const file = join(sdk, "i18n/locales", locale + ".json");
      this.addWatchFile(file);
      if (!tables.has(locale)) {
        // Apply customer exclusions BEFORE splitting, including the index.
        const data = filter(JSON.parse(readFileSync(file, "utf8")));
        tables.set(locale, splitDictionary(data, source));
      }
      const { primary, deferred, prefixes } = tables.get(locale);
      if (id.endsWith("-extra.js"))
        return "export default " + JSON.stringify(deferred);
      return [
        "export default " + JSON.stringify(primary) + ";",
        "export const supplement = {",
        "  prefixLength: " + prefixLength + ",",
        "  prefixes: " + JSON.stringify(prefixes) + ",",
        '  load: () => import("./extra.js").then(m => m.default)',
        "};",
      ].join("\n");
    },
  };
}
