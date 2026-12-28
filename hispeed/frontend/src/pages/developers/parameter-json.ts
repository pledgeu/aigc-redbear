export function parseParameterJson(text: string, required: unknown = []) {
  try {
    if (new TextEncoder().encode(text).length > 65536)
      return { value: null, error: "参数 JSON 超过 64 KiB。" };
    const value: unknown = JSON.parse(text);
    if (!value || typeof value !== "object" || Array.isArray(value))
      return { value: null, error: "参数 JSON 必须是对象。" };
    const parameters = value as Record<string, unknown>;
    JSON.stringify(parameters);
    const missing = Array.isArray(required)
      ? required.filter(
          (name): name is string =>
            typeof name === "string" &&
            !Object.prototype.hasOwnProperty.call(parameters, name),
        )
      : [];
    if (missing.length)
      return {
        value: null,
        error: "缺少必填参数 " + missing.join("、") + "。",
      };
    return { value: parameters, error: "" };
  } catch {
    return {
      value: null,
      error: "参数 JSON 格式无效，请检查括号、引号和逗号。",
    };
  }
}

export function requestFingerprint(value: unknown) {
  return JSON.stringify(value, (_name, item) =>
    item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(
          Object.keys(item)
            .sort()
            .map((name) => [name, item[name]]),
        )
      : item,
  );
}

export function requiresParameterJson(schema: Record<string, unknown> = {}) {
  if (
    Object.keys(schema).some(
      (key) =>
        ![
          "type",
          "properties",
          "required",
          "additionalProperties",
          "title",
          "description",
          "$schema",
        ].includes(key),
    )
  )
    return true;
  if (schema.additionalProperties && schema.additionalProperties !== false)
    return true;
  const properties = schema.properties;
  if (
    !properties ||
    typeof properties !== "object" ||
    Array.isArray(properties)
  )
    return false;
  return Object.entries(properties).some(([name, rule]) => {
    if (!rule || typeof rule !== "object" || Array.isArray(rule)) return true;
    const spec = rule as Record<string, unknown>;
    if (spec.type === "array") {
      const item = spec.items as Record<string, unknown> | undefined;
      return (
        !item ||
        item.type !== "string" ||
        Object.keys(spec).some(
          (key) =>
            ![
              "type",
              "items",
              "minItems",
              "maxItems",
              "default",
              "title",
              "description",
            ].includes(key),
        ) ||
        Object.keys(item).some(
          (key) => !["type", "enum", "minLength", "maxLength"].includes(key),
        ) ||
        (Array.isArray(item.enum) &&
          item.enum.some((value) => typeof value !== "string"))
      );
    }
    if (!["string", "integer", "number", "boolean"].includes(String(spec.type)))
      return true;
    if (
      Object.keys(spec).some(
        (key) =>
          // The callback is a single optional URL. Its format alone should
          // not force the entire Seedance form into raw JSON mode.
          !(
            key === "format" &&
            name === "callback_url" &&
            spec.type === "string" &&
            spec.format === "uri"
          ) &&
          ![
            "type",
            "enum",
            "default",
            "minimum",
            "maximum",
            "minLength",
            "maxLength",
            "title",
            "description",
            "examples",
          ].includes(key),
      )
    )
      return true;
    return (
      Array.isArray(spec.enum) &&
      spec.enum.some((value) => value === null || typeof value === "object")
    );
  });
}
