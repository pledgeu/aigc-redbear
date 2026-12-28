type Dictionary = Record<string, string>;
export function splitDictionary(
  table: Dictionary,
  source: string,
): {
  primary: Dictionary;
  deferred: Dictionary;
  prefixes: string[];
  prefixLength: number;
};
export function scopedLocales(filter?: (table: Dictionary) => unknown): {
  name: string;
  apply: "build";
  enforce: "pre";
  configResolved(config: { root: string }): void;
  resolveId(id: string, importer?: string): string | undefined;
  load(id: string): string | undefined;
};
