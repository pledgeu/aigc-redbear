import assert from "node:assert/strict";
import test from "node:test";
import {
  parseParameterJson,
  requestFingerprint,
  requiresParameterJson,
} from "../src/pages/developers/parameter-json.ts";

test("nested objects, arrays, nullable and empty string parameters retain exact JSON semantics", () => {
  const parameters = {
    references: [{ weight: 0.5, labels: ["a", "b"] }],
    options: { enabled: true },
    nullable: null,
    text: "",
  };
  assert.deepEqual(
    parseParameterJson(JSON.stringify(parameters)).value,
    parameters,
  );
});

test("malformed or non-object JSON blocks quoting without echoing submitted values", () => {
  for (const value of ['{"token":"private-value",', "[]", "null", '"text"']) {
    const result = parseParameterJson(value);
    assert.equal(result.value, null);
    assert.ok(result.error);
    assert.ok(!result.error.includes("private-value"));
  }
});

test("required fields block incomplete requests and 64 KiB applies to UTF-8 bytes", () => {
  assert.match(parseParameterJson("{}", ["references"]).error, /references/);
  assert.equal(
    parseParameterJson('{"references":null}', ["references"]).error,
    "",
  );
  assert.match(parseParameterJson("{}", ["toString"]).error, /toString/);
  assert.match(
    parseParameterJson(JSON.stringify({ text: "音".repeat(22000) })).error,
    /64 KiB/,
  );
});

test("reformatting JSON preserves retry identity while array ordering still changes the request", () => {
  const original = {
    parameters: { options: { weight: 1, style: "a" }, references: [1, 2] },
    prompt: "hello",
  };
  const reordered = {
    prompt: "hello",
    parameters: { references: [1, 2], options: { style: "a", weight: 1 } },
  };
  assert.equal(requestFingerprint(original), requestFingerprint(reordered));
  assert.notEqual(
    requestFingerprint(original),
    requestFingerprint({
      ...reordered,
      parameters: { ...reordered.parameters, references: [2, 1] },
    }),
  );
});

test("legacy scalar schemas keep the form while structured and conditional schemas use JSON", () => {
  const scalar = {
    type: "object",
    additionalProperties: false,
    required: ["quality"],
    properties: {
      quality: { type: "string", enum: ["standard", "high"] },
      duration: { type: "integer", minimum: 1, maximum: 10 },
    },
  };
  assert.equal(requiresParameterJson(scalar), false);
  assert.equal(
    requiresParameterJson({
      ...scalar,
      properties: { references: { type: "array", items: { type: "object" } } },
    }),
    true,
  );
  assert.equal(
    requiresParameterJson({
      ...scalar,
      properties: { nullable: { type: ["string", "null"] } },
    }),
    true,
  );
  assert.equal(
    requiresParameterJson({ ...scalar, oneOf: [{ required: ["quality"] }] }),
    true,
  );
  assert.equal(
    requiresParameterJson({ ...scalar, properties: { any: true } }),
    true,
  );
  assert.equal(requiresParameterJson({...scalar, properties: {
    presets: {type: "array", maxItems: 5, items: {type: "string", enum: ["cinema", "realistic"]}},
    documents: {type: "array", minItems: 1, maxItems: 64, items: {type: "string", maxLength: 4096}},
  }}), false);
  assert.equal(requiresParameterJson({...scalar, properties: {
    conditional: {type: "array", items: {type: "string", oneOf: [{const: "a"}]}},
  }}), true);
});
