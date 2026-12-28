/**
 * Collects every Chinese UI string from the frontend applications.
 *
 * The runtime in `src/localization.ts` translates rendered text, so this
 * extractor mirrors what reaches the DOM: one entry per rendered text node
 * or attribute. Text with interpolation becomes a pattern such as
 * `共 {0} 个`, matching the single text node Vue renders for it.
 */
import { readdir, readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { extname, join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

export const frontendRoot = fileURLToPath(
  new URL("../../../../", import.meta.url),
);
const require = createRequire(
  join(frontendRoot, "hidata_common_frontend/package.json"),
);
const ts = require("typescript");
const { parse: parseSfc } = require("@vue/compiler-sfc");

export const SOURCE_ROOTS = [
  { app: "common", dir: "hidata_common_frontend/src" },
  { app: "canvas", dir: "hidata_canvas_frontend/src" },
  { app: "admin", dir: "hidata_manage_frontend/src" },
  { app: "sdk", dir: "packages/frontend-sdk/src" },
];
const HTML_ENTRIES = [
  { app: "common", file: "hidata_common_frontend/index.html" },
  { app: "canvas", file: "hidata_canvas_frontend/index.html" },
  { app: "admin", file: "hidata_manage_frontend/index.html" },
];

const SCRIPT_EXTENSIONS = new Set([".ts", ".tsx", ".js", ".mjs"]);
const SKIPPED_PATHS = [
  `packages${sep}frontend-sdk${sep}src${sep}i18n${sep}`,
  `packages${sep}frontend-sdk${sep}src${sep}localization.ts`,
  // The language list shows every language under its own name.
  `packages${sep}frontend-sdk${sep}src${sep}LanguageSwitcher.vue`,
];
export const HAN = /[㐀-鿿]/;
/** Model prompts are sent to the API and shown only in editors, which stay untranslated. */
const PROMPT_NAME =
  /^(prompts?|negative|instructions?|system)$|(_prompt|_instruction|Prompt|PromptTemplate|PromptAddon|Instruction|Instructions)$/;
/** Mock fixtures only render in local mock mode. */
const MOCK_PATH = /[\\/]mocks?[\\/]|[-.]mock\.ts$/;
/** Lists matched against text a person typed; they are never shown. */
const MATCHING_NAME = /^(keywords|aliases|synonyms|triggers|terms)$/;
const PROMPT_FILE = /(-prompt|prompt-defaults)\.ts$/;
/** Modules that assemble model prompts: their long strings are prompt bodies. */
const PROMPT_BODY_FILE =
  /[\\/](character-studio|element-replacement|image-edit|story-production|physical-constraints|edit-catalog|director-studio|skills|doodle-controller|character-sheet|image-generation-tools)\.ts$/;
const MAX_PROMPT_MODULE_LENGTH = 44;
/** Longer script strings are prompt bodies rather than interface copy. */
const MAX_SCRIPT_LENGTH = 140;
const DYNAMIC = "\u0000";
/** Calls whose string arguments never reach the page. */
const SILENT_CALLEES = /^(console|logger|log)\b|\.(debug|info|warn|error|log)$/;

export const normalizeText = (value) => value.replace(/\s+/g, " ").trim();

function htmlFragments(html) {
  const withoutCode = html
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<!--[\s\S]*?-->/g, " ");
  const fragments = [];
  for (const match of ` >${withoutCode}< `.matchAll(/>([^<>]*)</g))
    fragments.push(match[1]);
  for (const match of withoutCode.matchAll(
    /\b(?:content|title|alt|placeholder|aria-label|data-tooltip|data-label|data-placeholder)=["']([^"']*)["']/g,
  ))
    fragments.push(match[1]);
  return fragments;
}

/** English copy in templates: needs translation for every locale except English. */
const LATIN_WORD = /[A-Za-z]{3,}/;
const LATIN_NOISE =
  /^[\w.-]+$|[<>{}=;_]|https?:|^[A-Z0-9 ._+-]+$|\.(png|jpe?g|svg|mp4|webp|gif)\b/;

function createCollector() {
  const entries = new Map();
  return {
    entries,
    addLatin(value, app, file) {
      const key = normalizeText(value);
      if (HAN.test(key) || !LATIN_WORD.test(key) || !/\s/.test(key)) return;
      if (LATIN_NOISE.test(key) || key.length > 120) return;
      const entry = entries.get(key) || {
        kind: "latin",
        apps: new Set(),
        files: new Set(),
      };
      entry.apps.add(app);
      if (entry.files.size < 3) entry.files.add(file);
      entries.set(key, entry);
    },
    add(parts, app, file, { fromScript = false } = {}) {
      // `parts` alternates literal text with `null` for a dynamic value.
      const literalText = parts.filter((part) => part !== null).join("");
      if (/[{}]/.test(literalText)) return;
      if (/<[a-zA-Z][^<>]*>/.test(literalText)) {
        // Markup built in script: only its text and attributes are rendered.
        const html = parts
          .map((part) => (part === null ? DYNAMIC : part))
          .join("");
        for (const fragment of htmlFragments(html)) {
          const pieces = fragment.split(DYNAMIC);
          this.add(
            pieces.flatMap((piece, index) => (index ? [null, piece] : [piece])),
            app,
            file,
          );
        }
        return;
      }
      let text = "";
      let index = 0;
      let previousDynamic = false;
      for (const part of parts) {
        if (part === null) {
          if (previousDynamic) continue;
          text += `{${index++}}`;
          previousDynamic = true;
        } else if (part) {
          text += part;
          previousDynamic = false;
        }
      }
      const key = normalizeText(text);
      const literal = key.replace(/\{\d+\}/g, "");
      if (!HAN.test(literal)) return;
      // Inline cue tags such as `[自然语气]` are inserted into the prompt as written.
      if (/^\[[^\]]+\]$/.test(key)) return;
      const isPattern = index > 0;
      if (fromScript && key.length > MAX_SCRIPT_LENGTH) return;
      if (
        fromScript &&
        key.length > MAX_PROMPT_MODULE_LENGTH &&
        PROMPT_BODY_FILE.test(file)
      )
        return;
      if (isPattern && !normalizeText(literal.replace(/[\s\p{P}\p{S}]/gu, "")))
        return;
      const entry = entries.get(key) || {
        kind: isPattern ? "pattern" : "phrase",
        apps: new Set(),
        files: new Set(),
      };
      entry.apps.add(app);
      if (entry.files.size < 3) entry.files.add(file);
      entries.set(key, entry);
    },
  };
}

function flattenConcatenation(node, parts) {
  if (ts.isParenthesizedExpression(node))
    return flattenConcatenation(node.expression, parts);
  if (
    ts.isBinaryExpression(node) &&
    node.operatorToken.kind === ts.SyntaxKind.PlusToken
  ) {
    flattenConcatenation(node.left, parts);
    flattenConcatenation(node.right, parts);
    return;
  }
  if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
    parts.push(node.text);
    return;
  }
  if (ts.isTemplateExpression(node)) {
    parts.push(node.head.text);
    for (const span of node.templateSpans) {
      parts.push(null, span.literal.text);
    }
    return;
  }
  parts.push(null);
}

function calleeName(node) {
  if (ts.isIdentifier(node)) return node.text;
  if (ts.isPropertyAccessExpression(node))
    return `${calleeName(node.expression)}.${node.name.text}`;
  return "";
}

function collectFromScript(code, scriptKind, collector, app, file) {
  const source = ts.createSourceFile(
    file,
    code,
    ts.ScriptTarget.Latest,
    true,
    scriptKind,
  );
  const options = { fromScript: true };
  const visit = (node) => {
    if (
      ts.isTypeNode(node) ||
      ts.isImportDeclaration(node) ||
      ts.isExportDeclaration(node)
    )
      return;
    if (
      (ts.isPropertyAssignment(node) || ts.isVariableDeclaration(node)) &&
      (ts.isIdentifier(node.name) || ts.isStringLiteral(node.name)) &&
      (PROMPT_NAME.test(node.name.text) ||
        MATCHING_NAME.test(node.name.text) ||
        node.name.text === "icon")
    )
      return;
    if (
      ts.isCallExpression(node) &&
      SILENT_CALLEES.test(calleeName(node.expression))
    )
      return;
    if (
      ts.isBinaryExpression(node) &&
      node.operatorToken.kind === ts.SyntaxKind.PlusToken
    ) {
      const parts = [];
      flattenConcatenation(node, parts);
      if (parts.some((part) => typeof part === "string" && HAN.test(part))) {
        collector.add(parts, app, file, options);
        // Dynamic operands may hold further literals of their own.
        const visitOperands = (operand) => {
          if (ts.isParenthesizedExpression(operand))
            return visitOperands(operand.expression);
          if (
            ts.isBinaryExpression(operand) &&
            operand.operatorToken.kind === ts.SyntaxKind.PlusToken
          ) {
            visitOperands(operand.left);
            visitOperands(operand.right);
          } else if (ts.isTemplateExpression(operand)) {
            operand.templateSpans.forEach((span) => visit(span.expression));
          } else if (
            !ts.isStringLiteral(operand) &&
            !ts.isNoSubstitutionTemplateLiteral(operand)
          ) {
            visit(operand);
          }
        };
        visitOperands(node);
        return;
      }
    }
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      collector.add([node.text], app, file, options);
      return;
    }
    if (ts.isTemplateExpression(node)) {
      const parts = [];
      flattenConcatenation(node, parts);
      collector.add(parts, app, file, options);
      node.templateSpans.forEach((span) => visit(span.expression));
      return;
    }
    if (ts.isJsxText(node)) {
      collector.add([node.text], app, file);
      return;
    }
    if (
      (ts.isPropertyAssignment(node) ||
        ts.isShorthandPropertyAssignment(node)) &&
      ts.isIdentifier(node.name) &&
      HAN.test(node.name.text)
    ) {
      collector.add([node.name.text], app, file, options);
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
}

function collectFromExpression(expression, collector, app, file) {
  if (!expression || !HAN.test(expression)) return;
  collectFromScript(`(${expression})`, ts.ScriptKind.TS, collector, app, file);
}

export const RENDERED_ATTRIBUTES = new Set([
  "aria-label",
  "alt",
  "placeholder",
  "title",
  "data-tooltip",
  "data-label",
  "data-placeholder",
]);

/** Vue template node types (see @vue/compiler-core NodeTypes). */
const NODE = {
  ELEMENT: 1,
  TEXT: 2,
  INTERPOLATION: 5,
  ATTRIBUTE: 6,
  DIRECTIVE: 7,
  IF: 9,
  FOR: 11,
};

function collectFromTemplate(node, collector, app, file) {
  if (!node) return;
  if (node.type === NODE.ELEMENT) {
    for (const prop of node.props || []) {
      if (prop.type === NODE.ATTRIBUTE) {
        if (!prop.value?.content) continue;
        collector.add([prop.value.content], app, file);
        if (RENDERED_ATTRIBUTES.has(prop.name))
          collector.addLatin(prop.value.content, app, file);
      } else if (prop.type === NODE.DIRECTIVE) {
        collectFromExpression(prop.exp?.content, collector, app, file);
      }
    }
  }
  const children = node.children || [];
  let run = [];
  const flush = () => {
    if (run.length) collector.add(run, app, file);
    if (run.length === 1 && run[0] !== null)
      collector.addLatin(run[0], app, file);
    run = [];
  };
  for (const child of children) {
    if (child.type === NODE.TEXT) run.push(child.content);
    else if (child.type === NODE.INTERPOLATION) {
      run.push(null);
      collectFromExpression(child.content?.content, collector, app, file);
    } else {
      flush();
      collectFromTemplate(child, collector, app, file);
    }
  }
  flush();
}

function collectFromHtml(html, collector, app, file) {
  for (const fragment of htmlFragments(html))
    collector.add([fragment], app, file);
}

async function listFiles(directory) {
  const files = [];
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) files.push(...(await listFiles(path)));
    else files.push(path);
  }
  return files;
}

/** Returns Map<sourceText, { kind, apps: string[], files: string[] }>. */
export async function extractSources() {
  const collector = createCollector();
  for (const { app, dir } of SOURCE_ROOTS) {
    for (const path of await listFiles(join(frontendRoot, dir))) {
      if (SKIPPED_PATHS.some((skipped) => path.includes(skipped))) continue;
      if (/\.d\.ts$/.test(path) || /\.(test|spec)\.[a-z]+$/.test(path))
        continue;
      if (PROMPT_FILE.test(path) || MOCK_PATH.test(path)) continue;
      const extension = extname(path);
      const file = relative(frontendRoot, path);
      if (extension === ".vue") {
        const { descriptor } = parseSfc(await readFile(path, "utf8"), {
          filename: path,
        });
        if (descriptor.template?.ast)
          collectFromTemplate(descriptor.template.ast, collector, app, file);
        for (const block of [descriptor.script, descriptor.scriptSetup]) {
          if (!block) continue;
          const kind =
            block.lang === "tsx" ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
          collectFromScript(block.content, kind, collector, app, file);
        }
      } else if (SCRIPT_EXTENSIONS.has(extension)) {
        const kind =
          extension === ".tsx" ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
        collectFromScript(
          await readFile(path, "utf8"),
          kind,
          collector,
          app,
          file,
        );
      }
    }
  }
  for (const { app, file } of HTML_ENTRIES) {
    collectFromHtml(
      await readFile(join(frontendRoot, file), "utf8"),
      collector,
      app,
      file,
    );
  }
  const result = new Map();
  for (const [key, entry] of [...collector.entries].sort((a, b) =>
    a[0].localeCompare(b[0], "zh"),
  )) {
    result.set(key, {
      kind: entry.kind,
      apps: [...entry.apps].sort(),
      files: [...entry.files],
    });
  }
  return result;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const sources = await extractSources();
  const byApp = {};
  let patterns = 0;
  let latin = 0;
  let characters = 0;
  for (const [key, entry] of sources) {
    if (entry.kind === "pattern") patterns += 1;
    if (entry.kind === "latin") latin += 1;
    characters += key.length;
    for (const app of entry.apps) byApp[app] = (byApp[app] || 0) + 1;
  }
  console.log(
    JSON.stringify(
      { total: sources.size, patterns, latin, characters, byApp },
      null,
      2,
    ),
  );
}
