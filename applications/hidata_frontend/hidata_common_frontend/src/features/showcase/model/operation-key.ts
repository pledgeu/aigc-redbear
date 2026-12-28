import { getCachedUser } from "@/shared/api/auth";
import { mockEnabled } from "@/shared/config/runtime";
const memory = new Map<string, { payload: string; key: string }>();
/** Keep an uncertain POST identical across reloads, scoped to user and environment. */
export function retainedShowcaseKey(scope: string, input: unknown) {
  const storageKey = `hidata.showcase.operation.${mockEnabled ? "mock" : "real"}.${getCachedUser()?.id || "guest"}.${scope}`;
  const payload = JSON.stringify(input);
  let retained = memory.get(storageKey);
  try {
    const raw = sessionStorage.getItem(storageKey);
    if (raw) retained = JSON.parse(raw);
  } catch {
    /* Memory retains current-page retries if session storage is unavailable. */
  }
  if (
    !retained ||
    retained.payload !== payload ||
    typeof retained.key !== "string"
  )
    retained = {
      payload,
      key: `${scope.startsWith("publish") ? "publish" : "remix"}:${crypto.randomUUID()}`,
    };
  memory.set(storageKey, retained);
  try {
    sessionStorage.setItem(storageKey, JSON.stringify(retained));
  } catch {
    /* Unavailable storage does not invent a server result. */
  }
  return retained.key;
}
