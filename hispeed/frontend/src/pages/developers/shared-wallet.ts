type WalletEvents = Pick<Window, "addEventListener" | "removeEventListener" | "setInterval" | "clearInterval">;
type PageVisibility = Pick<Document, "visibilityState" | "addEventListener" | "removeEventListener">;

/** Shared checkout, other tabs and API clients all change the same account wallet. */
export function syncSharedWallet(
  refresh: () => void,
  events: WalletEvents = window,
  page: PageVisibility = document,
  now: () => number = Date.now,
) {
  let stopped = false;
  let lastRefresh = -Infinity;
  const update = () => {
    if (stopped || page.visibilityState !== "visible" || now() - lastRefresh < 1000) return;
    lastRefresh = now();
    refresh();
  };
  for (const name of ["focus", "pageshow", "hidata:points-updated"]) events.addEventListener(name, update);
  page.addEventListener("visibilitychange", update);
  const interval = events.setInterval(update, 30_000);
  return () => {
    stopped = true;
    events.clearInterval(interval);
    for (const name of ["focus", "pageshow", "hidata:points-updated"]) events.removeEventListener(name, update);
    page.removeEventListener("visibilitychange", update);
  };
}
