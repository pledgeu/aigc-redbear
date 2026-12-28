import { readdir, readFile } from "node:fs/promises";
import { extname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const sourceRoot = fileURLToPath(new URL("../src/", import.meta.url));
const supportedExtensions = new Set([".css", ".ts", ".vue"]);
const forbiddenPatterns = [
  { label: "legacy Canvas workflow naming", pattern: /workflow/i },
  {
    label: "legacy nested Canvas collection path",
    pattern: /\/api\/canvas\/(?:workflows|canvases)/i,
  },
];

const sourceFiles = [];
const collectSourceFiles = async (directory) => {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) await collectSourceFiles(path);
    else if (supportedExtensions.has(extname(entry.name)))
      sourceFiles.push(path);
  }
};

await collectSourceFiles(sourceRoot);

const violations = [];
for (const file of sourceFiles) {
  const content = await readFile(file, "utf8");
  for (const rule of forbiddenPatterns) {
    if (rule.pattern.test(content)) {
      violations.push(`${relative(sourceRoot, file)}: ${rule.label}`);
    }
  }
}

if (violations.length > 0) {
  throw new Error(`Canvas contract violations:\n${violations.join("\n")}`);
}

console.log(
  `Canvas contract check passed for ${sourceFiles.length} source files.`,
);
