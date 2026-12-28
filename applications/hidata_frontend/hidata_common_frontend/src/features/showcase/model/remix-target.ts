/** Accept only known local application paths returned by the remix service. */
export function resolveRemixTarget(value: unknown): string | null {
  if (
    typeof value !== "string" ||
    !value.startsWith("/") ||
    value.startsWith("//") ||
    /[\\\u0000-\u0020]|%5c|%0[0-9a-f]|%1[0-9a-f]/i.test(value)
  )
    return null;
  try {
    const url = new URL(value, "https://hidata.invalid");
    if (
      url.origin !== "https://hidata.invalid" ||
      !/^\/(?:canvas|projects)(?:[/?#]|$)/.test(url.pathname)
    )
      return null;
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return null;
  }
}
