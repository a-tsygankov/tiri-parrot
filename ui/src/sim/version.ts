// Version line and update notice of the simulator's pages. They have no service worker,
// so they use the shared version-manifest check (a-tsygankov/tools skills/pwa-reference/version-check.mjs).
import { UI_BUILD, UI_VERSION } from "../build-info.js";
import { UPDATE_ATTEMPT_KEY, checkUiVersion, releaseId, updateNotice, type UiRelease } from "../update.js";

export const OWN: UiRelease = { ui: UI_VERSION, build: UI_BUILD };
export const OWN_ID = releaseId(OWN);

/** "0.8.0+b91ad0f84b3a" as "0.8.0 (b91ad0f)". */
export const short = (version: string): string => version.replace(/\+(\w{1,7})\w*$/, " ($1)");

/** Checks at start, on return to the page, on reconnect and when `check` is called. Reloads only on a tap. */
export function watchVersion(): { check(): void } {
  const box = document.getElementById("old-page")!, button = document.getElementById("reload") as HTMLButtonElement;
  let remote: UiRelease | null = null, busy = false;
  const check = async (): Promise<void> => {
    if (busy || document.visibilityState === "hidden") return;
    busy = true;
    const result = await checkUiVersion(OWN, "/dist/version.json", (url, init) => fetch(url, init), location.href);
    busy = false;
    if (result.status === "unavailable") return;
    remote = result.status === "update" ? result.remote : null;
    let attempted: string | null = null;
    try {
      attempted = sessionStorage.getItem(UPDATE_ATTEMPT_KEY);
      if (remote === null) sessionStorage.removeItem(UPDATE_ATTEMPT_KEY);
    } catch { /* private mode */ }
    const notice = updateNotice({ current: OWN, remote, workerWaiting: false, attempted, mayMove: false, hasDraft: false, confirming: false });
    box.hidden = notice === null;
    document.getElementById("old-text")!.textContent = notice?.text ?? "";
    button.hidden = notice?.button !== "reload";
  };
  button.addEventListener("click", () => {
    try {
      if (remote) sessionStorage.setItem(UPDATE_ATTEMPT_KEY, releaseId(remote));
    } catch { /* private mode */ }
    location.reload();
  });
  document.addEventListener("visibilitychange", () => void check());
  window.addEventListener("online", () => void check());
  window.addEventListener("pageshow", () => void check());
  void check();
  return { check: () => void check() };
}
