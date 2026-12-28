/**
 * Translates rendered Chinese interface text with a locale dictionary.
 *
 * Dictionary keys are source strings as they reach the page. A key holding
 * `{0}`, `{1}` … is a pattern: the numbered slots stand for runtime values.
 */
export type PhraseTable = Record<string, string>;

export interface Translator {
  /** Returns the translation, or `null` when the text must stay as it is. */
  translate(text: string): string | null;
}

interface Pattern {
  target: string;
  /** Count of fixed characters; more specific patterns are tried first. */
  weight: number;
  /** Loose patterns only accept Chinese values that are themselves translatable. */
  loose: boolean;
  /** Fixed pieces in order; all must be present before the expression runs. */
  literals: string[];
  regex: RegExp;
}

const HAN = /[㐀-鿿]/;
const HAN_GLOBAL = /[㐀-鿿]/g;
const SLOT = /\{(\d+)\}/g;
/** A slot touching Chinese text is part of the wording, not a separate name. */
const SLOT_BESIDE_HAN = /[㐀-鿿]\s*\{\d+\}|\{\d+\}\s*[㐀-鿿]/;
const CLAUSE_BREAK = /([，；。！？\n])/;
const MAX_TEXT_LENGTH = 600;
const MAX_PATTERN_LENGTH = 300;
const MAX_COMPOUND_LENGTH = 80;
const MAX_DEPTH = 3;
const MAX_CLAUSES = 8;
const CACHE_LIMIT = 8000;

/** Chinese punctuation left between translated pieces. */
const PUNCTUATION: Record<string, string> = {
  "，": ", ",
  "、": ", ",
  "；": "; ",
  "：": ": ",
  "。": ". ",
  "！": "! ",
  "？": "? ",
  "（": " (",
  "）": ") ",
  "【": " [",
  "】": "] ",
  "“": '"',
  "”": '"',
  "「": '"',
  "」": '"',
  "《": '"',
  "》": '"',
};

const collapse = (value: string) => value.replace(/\s+/g, " ").trim();
const escapeRegExp = (value: string) =>
  value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

function compilePattern(source: string, target: string): Pattern | null {
  const literals = source.split(/\{\d+\}/);
  const slots = [...source.matchAll(SLOT)].map((match) => match[1]);
  const fixed = literals.join("");
  if (!collapse(fixed)) return null;
  const fixedHan = (fixed.match(HAN_GLOBAL) || []).length;
  let expression = "^";
  literals.forEach((literal, index) => {
    expression += literal.split(/\s+/).map(escapeRegExp).join("\\s*");
    if (index < slots.length) expression += `(?<s${slots[index]}>.+?)`;
  });
  try {
    return {
      target,
      weight: fixed.replace(/\s/g, "").length,
      loose: fixedHan < 2 || (fixedHan < 4 && SLOT_BESIDE_HAN.test(source)),
      literals: literals
        .flatMap((literal) => literal.split(/\s+/))
        .filter(Boolean),
      regex: new RegExp(`${expression}$`, "s"),
    };
  } catch {
    return null;
  }
}

/** Dates and large numbers the application formatted for Chinese readers. */
function formatChineseValue(text: string, locale: string): string | null {
  const date = /^(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日$/.exec(text);
  if (date) {
    const year = date[1] ? Number(date[1]) : 2000;
    const value = new Date(
      Date.UTC(year, Number(date[2]) - 1, Number(date[3])),
    );
    return new Intl.DateTimeFormat(locale, {
      timeZone: "UTC",
      year: date[1] ? "numeric" : undefined,
      month: "short",
      day: "numeric",
    }).format(value);
  }
  const discount = /^(\d+(?:\.\d+)?)\s*折$/.exec(text);
  if (discount && Number(discount[1]) > 0 && Number(discount[1]) <= 10) {
    const percent = new Intl.NumberFormat(locale, {
      style: "percent",
      maximumFractionDigits: 1,
    }).format(1 - Number(discount[1]) / 10);
    const language = locale.split("-")[0];
    if (language === "en") return `${percent} off`;
    if (language === "id") return `Diskon ${percent}`;
    if (language === "ja") return `${percent}オフ`;
    if (language === "ko") return `${percent} 할인`;
    if (language === "th") return `ลด ${percent}`;
  }
  const amount = /^(\d+(?:\.\d+)?)\s*(万|亿)$/.exec(text);
  if (amount)
    return new Intl.NumberFormat(locale, {
      notation: "compact",
      maximumFractionDigits: 2,
    }).format(Number(amount[1]) * (amount[2] === "万" ? 1e4 : 1e8));
  return null;
}

function containsInOrder(text: string, literals: string[]): boolean {
  let from = 0;
  for (const literal of literals) {
    const index = text.indexOf(literal, from);
    if (index < 0) return false;
    from = index + literal.length;
  }
  return true;
}

/** The longest fixed run of a pattern, used to find candidate patterns quickly. */
function anchorOf(source: string): string {
  return source
    .split(/\{\d+\}|\s+/)
    .reduce((best, piece) => (piece.length > best.length ? piece : best), "");
}

export function createTranslator(
  table: PhraseTable,
  locale: string,
): Translator {
  const phrases = new Map<string, string>();
  const patternSources = new Map<string, Array<[string, string]>>();
  const compiled = new Map<string, Pattern | null>();
  /** Phrases grouped by first character, longest first, for compound text. */
  const byFirstCharacter = new Map<string, string[]>();
  const cache = new Map<string, string | null>();
  const keepsChinesePunctuation = locale.startsWith("ja");
  const joinsWithSpaces = !/^(ja|th)/.test(locale);

  for (const [source, target] of Object.entries(table)) {
    if (!/\{\d+\}/.test(source)) {
      phrases.set(source, target);
      if (!HAN.test(source)) continue;
      const first = source[0]!;
      const group = byFirstCharacter.get(first);
      if (group) group.push(source);
      else byFirstCharacter.set(first, [source]);
      continue;
    }
    const anchor = anchorOf(source);
    if (!anchor) continue;
    const key = anchor.slice(0, 2);
    const group = patternSources.get(key);
    if (group) group.push([source, target]);
    else patternSources.set(key, [[source, target]]);
  }
  for (const group of byFirstCharacter.values())
    group.sort((a, b) => b.length - a.length);

  function candidatePatterns(text: string): Pattern[] {
    const found = new Set<Pattern>();
    for (let index = 0; index < text.length; index += 1) {
      for (const key of [text[index]!, text.slice(index, index + 2)]) {
        const group = patternSources.get(key);
        if (!group) continue;
        for (const [source, target] of group) {
          let pattern = compiled.get(source);
          if (pattern === undefined) {
            pattern = compilePattern(source, target);
            compiled.set(source, pattern);
          }
          if (pattern) found.add(pattern);
        }
      }
    }
    return [...found].sort((a, b) => b.weight - a.weight);
  }

  function matchPattern(text: string, depth: number): string | null {
    if (text.length > MAX_PATTERN_LENGTH) return null;
    for (const pattern of candidatePatterns(text)) {
      if (!containsInOrder(text, pattern.literals)) continue;
      const groups = pattern.regex.exec(text)?.groups;
      if (!groups) continue;
      const values: Record<string, string> = {};
      let accepted = true;
      for (const [name, raw] of Object.entries(groups)) {
        const value = raw.trim();
        const translated = HAN.test(value) ? resolve(value, depth + 1) : value;
        if (translated === null && pattern.loose) {
          accepted = false;
          break;
        }
        values[name.slice(1)] = translated ?? value;
      }
      if (!accepted) continue;
      return pattern.target.replace(
        SLOT,
        (_, slot: string) => values[slot] ?? "",
      );
    }
    return null;
  }

  function join(pieces: string[]): string {
    let result = "";
    for (const piece of pieces) {
      if (!piece) continue;
      const needsSpace =
        joinsWithSpaces &&
        /[\p{L}\p{N}]$/u.test(result) &&
        /^[\p{L}\p{N}]/u.test(piece);
      result += needsSpace ? ` ${piece}` : piece;
    }
    return result.replace(/ {2,}/g, " ");
  }

  /**
   * Translates text made up entirely of known phrases, such as `图片 · 已上传`.
   * Text with any unknown Chinese is left alone so that names and prose a
   * person typed are not half-translated.
   */
  function matchCompound(text: string): string | null {
    if (text.length > MAX_COMPOUND_LENGTH) return null;
    const size = text.length;
    const cost = new Array<number>(size + 1).fill(Infinity);
    const step = new Array<{ length: number; value: string } | null>(
      size + 1,
    ).fill(null);
    cost[size] = 0;
    for (let index = size - 1; index >= 0; index -= 1) {
      const character = text[index]!;
      if (!HAN.test(character)) {
        const digits = /^\d+(?:\.\d+)?/.exec(text.slice(index))?.[0];
        const unit = digits
          ? /^( ?)([㐀-鿿]{1,3})/.exec(text.slice(index + digits.length))
          : null;
        // A number followed by a unit, such as `3 张` or `10秒`.
        for (let length = unit?.[2]!.length ?? 0; length > 0; length -= 1) {
          const word = unit![2]!.slice(0, length);
          const target = table[`{0} ${word}`] ?? table[`{0}${word}`];
          const consumed = digits!.length + unit![1]!.length + length;
          if (target && cost[index + consumed]! + 1 < cost[index]!) {
            cost[index] = cost[index + consumed]! + 1;
            step[index] = {
              length: consumed,
              value: target.replace("{0}", digits!),
            };
          }
        }
        if (cost[index + 1]! < cost[index]!) {
          cost[index] = cost[index + 1]!;
          step[index] = {
            length: 1,
            value: keepsChinesePunctuation
              ? character
              : (PUNCTUATION[character] ?? character),
          };
        }
        continue;
      }
      for (const phrase of byFirstCharacter.get(character) || []) {
        if (!text.startsWith(phrase, index)) continue;
        const end = index + phrase.length;
        if (
          phrase.length === 1 &&
          (HAN.test(text[index - 1] ?? "") || HAN.test(text[end] ?? ""))
        )
          continue;
        if (cost[end]! + 1 < cost[index]!) {
          cost[index] = cost[end]! + 1;
          step[index] = { length: phrase.length, value: phrases.get(phrase)! };
        }
      }
    }
    if (!Number.isFinite(cost[0]!) || cost[0] === 0) return null;
    const pieces: string[] = [];
    let passthrough = "";
    for (let index = 0; index < size;) {
      const current = step[index]!;
      if (
        current.length === 1 &&
        !HAN.test(text[index]!) &&
        current.value === text[index]
      ) {
        passthrough += current.value;
      } else {
        if (passthrough) pieces.push(passthrough);
        passthrough = "";
        pieces.push(current.value);
      }
      index += current.length;
    }
    if (passthrough) pieces.push(passthrough);
    return collapseSpaces(join(pieces));
  }

  const collapseSpaces = (value: string) =>
    value
      .replace(/ {2,}/g, " ")
      .replace(/ ([,.;:!?)\]])/g, "$1")
      .trim();

  /**
   * Translates a sentence assembled from several messages by splitting it at
   * clause punctuation. Neighbouring clauses are tried together first because
   * a single message may contain punctuation of its own.
   */
  function matchClauses(text: string, depth: number): string | null {
    const parts = text.split(CLAUSE_BREAK);
    const count = (parts.length + 1) / 2;
    if (count < 2 || count > MAX_CLAUSES) return null;
    const clause = (index: number) => parts[index * 2]!;
    const breakBefore = (index: number) => (index ? parts[index * 2 - 1]! : "");
    const cost = new Array<number>(count + 1).fill(Infinity);
    const step = new Array<{ end: number; value: string } | null>(
      count + 1,
    ).fill(null);
    cost[count] = 0;
    for (let start = count - 1; start >= 0; start -= 1) {
      for (let end = count; end > start; end -= 1) {
        if (!Number.isFinite(cost[end]!) || cost[end]! + 1 >= cost[start]!)
          continue;
        if (start === 0 && end === count) continue;
        let body = "";
        for (let index = start; index < end; index += 1)
          body += (index > start ? breakBefore(index) : "") + clause(index);
        const lead = breakBefore(start);
        const trimmed = body.trim();
        let value: string | null;
        if (!trimmed) value = lead ? punctuate(lead).trimEnd() : "";
        else {
          // Message fragments are often written with their leading punctuation.
          value = lead ? resolveWhole(`${lead}${trimmed}`, depth + 1) : null;
          if (value === null) {
            const translated = HAN.test(trimmed)
              ? resolveWhole(trimmed, depth + 1)
              : trimmed;
            if (translated === null) continue;
            value = `${lead ? punctuate(lead) : ""}${translated}`;
          }
        }
        cost[start] = cost[end]! + 1;
        step[start] = { end, value };
      }
    }
    if (!Number.isFinite(cost[0]!)) return null;
    let result = "";
    for (let index = 0; index < count; index = step[index]!.end)
      result += step[index]!.value;
    return collapseSpaces(result);
  }

  const punctuate = (mark: string) =>
    keepsChinesePunctuation ? mark : (PUNCTUATION[mark] ?? mark);

  function resolveWhole(text: string, depth: number): string | null {
    const exact = phrases.get(text);
    if (exact !== undefined) return exact;
    if (!HAN.test(text) || depth > MAX_DEPTH) return null;
    const formatted = formatChineseValue(text, locale);
    if (formatted !== null) return formatted;
    return matchPattern(text, depth) ?? matchCompound(text);
  }

  function resolve(text: string, depth: number): string | null {
    const whole = resolveWhole(text, depth);
    if (whole !== null || !HAN.test(text) || depth > MAX_DEPTH) return whole;
    return matchClauses(text, depth);
  }

  return {
    translate(value) {
      if (!value || value.length > MAX_TEXT_LENGTH) return null;
      const content = collapse(value);
      if (!content) return null;
      let translated = cache.get(content);
      if (translated === undefined) {
        translated = resolve(content, 0);
        if (translated === content) translated = null;
        if (cache.size >= CACHE_LIMIT) cache.clear();
        cache.set(content, translated);
      }
      if (translated === null) return null;
      const leading = /^\s*/.exec(value)![0];
      const trailing = /\s*$/.exec(value.slice(leading.length))![0];
      return `${leading}${translated}${trailing}`;
    },
  };
}
