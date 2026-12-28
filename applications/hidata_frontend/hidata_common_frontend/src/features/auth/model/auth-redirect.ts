function cleanTarget(target: string): string {
  const value = target.trim();
  return /[\\\u0000-\u0020]|%5c|%0[0-9a-f]|%1[0-9a-f]/i.test(value)
    ? ""
    : value;
}
/** Creator return URLs must remain root-relative and cannot replay the login page. */
export function creatorRedirectTarget(target: string): string {
  const value = cleanTarget(target);
  if (
    !value.startsWith("/") ||
    value.startsWith("//") ||
    /^\/(?:[?#]|$)/.test(value) ||
    /^\/login(?:[/?#]|$)/i.test(value)
  )
    return "/home";
  return value;
}
/** A management return URL must belong to the explicitly allowed application origin. */
export function isAdminRedirectTarget(
  target: string,
  allowedOrigin: string,
): boolean {
  const value = cleanTarget(target);
  if (!value || value.startsWith("//")) return false;
  if (value.startsWith("/")) return false;
  try {
    const url = new URL(value);
    return (
      ["http:", "https:"].includes(url.protocol) &&
      !url.username &&
      !url.password &&
      url.origin === new URL(allowedOrigin).origin
    );
  } catch {
    return false;
  }
}

/** School/company owners enter their scoped console after authentication. */
export function workspaceRedirectTarget(target: string, ownsGroup: boolean, role?: string): string {
  const destination = creatorRedirectTarget(target);
  if (role === "admin" || role === "super_admin") {
    return /^\/(group|channel)(?:[/?#]|$)/.test(destination) ? "/home" : destination;
  }
  return ownsGroup ? "/group" : destination;
}
