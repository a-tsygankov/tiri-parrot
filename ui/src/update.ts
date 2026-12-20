// UI release checks for the installed app, following the shared contract
// (a-tsygankov/tools skills/release-engineering and skills/pwa-reference):
//
// - The running UI version and build are bundled in code (build-info.ts).
// - /version.json is the deployed UI version. It is fetched network-only on
//   startup, when the app returns to the foreground, when the network comes
//   back, when the control link reconnects and every 15 minutes while visible.
// - The service worker of a new release installs and waits. A non-blocking notice
//   offers Reload; only that tap activates it (SKIP_WAITING), and only the tab
//   that asked reloads.
// - Safety and unsaved work come first: Reload is held back while the robot may
//   move, and asks before discarding a typed but not submitted token link.
// - A failed check never blocks the app or claims an update. A reload that did not
//   change the build is detected and not offered again (no reload loops).

export interface UiRelease {
  ui: string;
  build?: string;
}

export type CheckResult =
  | { status: "unavailable" }
  | { status: "current"; remote: UiRelease }
  | { status: "update"; remote: UiRelease };

/** Same as the shared version-check.mjs: a hung request counts as unavailable. */
export const CHECK_TIMEOUT_MS = 5000;

type Fetcher = (url: string, init: RequestInit) => Promise<{ ok: boolean; json(): Promise<unknown> }>;

/** Port of skills/pwa-reference/version-check.mjs with types. */
export async function checkUiVersion(current: UiRelease, url: string, fetcher: Fetcher, base: string): Promise<CheckResult> {
  let remote: UiRelease;
  try {
    const target = new URL(url, base);
    target.searchParams.set("_version_check", String(Date.now()));
    const controller = typeof AbortController === "function" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS) : null;
    let response: Awaited<ReturnType<Fetcher>>;
    try {
      const init: RequestInit = { cache: "no-store", credentials: "same-origin" };
      if (controller) init.signal = controller.signal;
      response = await fetcher(target.href, init);
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
    if (!response.ok) return { status: "unavailable" };
    const body = (await response.json()) as { ui?: unknown; build?: unknown } | null;
    if (!body || typeof body.ui !== "string" || !body.ui) return { status: "unavailable" };
    remote = typeof body.build === "string" ? { ui: body.ui, build: body.build } : { ui: body.ui };
  } catch {
    return { status: "unavailable" };
  }
  return differs(current, remote) ? { status: "update", remote } : { status: "current", remote };
}

export function differs(current: UiRelease, remote: UiRelease): boolean {
  if (remote.ui !== current.ui) return true;
  return typeof remote.build === "string" && typeof current.build === "string" && remote.build !== current.build;
}

export function releaseLabel(r: UiRelease): string {
  return r.build ? `${r.ui} (${r.build.slice(0, 7)})` : r.ui;
}

/** Compare dotted versions numerically; non-numeric parts compare as 0. */
export function compareVersions(a: string, b: string): number {
  const pa = a.split(".").map((x) => Number.parseInt(x, 10) || 0);
  const pb = b.split(".").map((x) => Number.parseInt(x, 10) || 0);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const d = (pa[i] ?? 0) - (pb[i] ?? 0);
    if (d !== 0) return Math.sign(d);
  }
  return 0;
}

export type ReloadButton = "reload" | "confirm" | "blocked" | "none";

export interface NoticeInput {
  current: UiRelease;
  /** Deployed release from /version.json, if a check said it differs. */
  remote: UiRelease | null;
  /** A new service worker is installed and waiting. */
  workerWaiting: boolean;
  /** The release id this tab already reloaded for (session storage), if any. */
  attempted: string | null;
  /** The robot may move (armed, waiting for the hold, or rearm pending). */
  mayMove: boolean;
  /** Typed input that a reload would discard. */
  hasDraft: boolean;
  /** The owner already tapped Reload once and was asked to confirm. */
  confirming: boolean;
}

export interface Notice {
  text: string;
  button: ReloadButton;
}

export function releaseId(r: UiRelease): string {
  return `${r.ui}+${r.build ?? ""}`;
}

/** What the update notice says and whether Reload may be pressed. Null hides it. */
export function updateNotice(i: NoticeInput): Notice | null {
  if (!i.remote && !i.workerWaiting) return null;
  if (i.remote && i.attempted === releaseId(i.remote)) {
    return {
      text: `Reloading did not load UI ${releaseLabel(i.remote)}; this is still ${releaseLabel(i.current)}. Close the app completely and open it again.`,
      button: "none",
    };
  }
  let text: string;
  if (!i.remote) text = "A new version of the app is ready.";
  else if (compareVersions(i.remote.ui, i.current.ui) < 0) text = `A different UI version is deployed (${releaseLabel(i.remote)}, a rollback). This is ${releaseLabel(i.current)}.`;
  else text = `UI ${releaseLabel(i.remote)} is available. This is ${releaseLabel(i.current)}.`;
  if (i.mayMove) return { text: `${text} Stop play to update.`, button: "blocked" };
  if (i.hasDraft) {
    return i.confirming
      ? { text: `${text} Reloading clears the link you typed. Tap Reload again to continue.`, button: "reload" }
      : { text, button: "confirm" };
  }
  return { text, button: "reload" };
}

export const UPDATE_ATTEMPT_KEY = "tiri-update-attempt";
export const CHECK_INTERVAL_MS = 15 * 60 * 1000;

export interface UpdateHooks {
  current: UiRelease;
  mayMove(): boolean;
  hasDraft(): boolean;
  /** Draw (or hide, on null) the notice. Reload calls `reload`, Dismiss calls `dismiss`. */
  show(notice: Notice | null): void;
}

/**
 * Browser wiring. Call `check()` on any extra trigger (the control link
 * reconnecting) and `refresh()` when safety state changes.
 */
export class UpdateManager {
  private remote: UiRelease | null = null;
  private waiting: ServiceWorker | null = null;
  private registration: ServiceWorkerRegistration | null = null;
  private reloading = false;
  private confirming = false;
  private dismissedFor: string | null = null;
  private lastShown: string | null = null;

  constructor(private readonly hooks: UpdateHooks) {}

  start(): void {
    const sw = "serviceWorker" in navigator && window.isSecureContext ? navigator.serviceWorker : null;
    if (sw) {
      sw.addEventListener("controllerchange", () => {
        if (this.reloading) location.reload();
        else {
          // Another tab activated a new release. This tab keeps running; ask the
          // server what is deployed so the notice can say so, and let this owner choose.
          this.waiting = null;
          this.check();
          this.refresh();
        }
      });
      sw.register("/sw.js", { scope: "/", updateViaCache: "none" }).then((registration) => {
        this.registration = registration;
        const watch = (w: ServiceWorker | null) => w?.addEventListener("statechange", () => {
          if (w.state === "installed" && sw.controller) this.offer(w);
        });
        if (registration.waiting && sw.controller) this.offer(registration.waiting);
        if (registration.installing) watch(registration.installing);
        registration.addEventListener("updatefound", () => watch(registration.installing));
        this.check();
      }).catch(() => { /* no offline shell; the app still works online */ });
    }
    this.check();
    document.addEventListener("visibilitychange", () => this.check());
    window.addEventListener("online", () => this.check());
    window.addEventListener("pageshow", () => this.check());
    window.setInterval(() => this.check(), CHECK_INTERVAL_MS);
  }

  /** Never throws and never blocks: the next trigger retries. */
  check(): void {
    if (document.visibilityState !== "visible" || !navigator.onLine) return;
    this.registration?.update().catch(() => {});
    void checkUiVersion(this.hooks.current, "/version.json", (u, init) => fetch(u, init), location.href).then((r) => {
      if (r.status === "unavailable") return; // offline or not deployed: keep the last answer
      this.remote = r.status === "update" ? r.remote : null;
      if (r.status === "current") sessionStorage.removeItem(UPDATE_ATTEMPT_KEY);
      this.refresh();
    });
  }

  private offer(w: ServiceWorker): void {
    this.waiting = w;
    this.refresh();
  }

  private noticeKey(): string {
    return `${this.remote ? releaseId(this.remote) : ""}|${this.waiting?.state === "installed" ? "w" : ""}`;
  }

  refresh(): void {
    const waitingNow = this.waiting !== null && this.waiting.state === "installed";
    const key = this.noticeKey();
    if (key !== this.lastShown) this.confirming = false;
    this.lastShown = key;
    if (this.dismissedFor === key) return this.hooks.show(null);
    this.hooks.show(updateNotice({
      current: this.hooks.current,
      remote: this.remote,
      workerWaiting: waitingNow,
      attempted: sessionStorage.getItem(UPDATE_ATTEMPT_KEY),
      mayMove: this.hooks.mayMove(),
      hasDraft: this.hooks.hasDraft(),
      confirming: this.confirming,
    }));
  }

  dismiss(): void {
    this.dismissedFor = this.noticeKey();
    this.hooks.show(null);
  }

  /** The Reload button. Re-checks safety itself; the button state is only a hint. */
  reload(): void {
    if (this.hooks.mayMove()) return this.refresh();
    if (this.hooks.hasDraft() && !this.confirming) {
      this.confirming = true;
      return this.refresh();
    }
    if (this.remote) sessionStorage.setItem(UPDATE_ATTEMPT_KEY, releaseId(this.remote));
    this.reloading = true;
    if (this.waiting && this.waiting.state === "installed") this.waiting.postMessage({ type: "SKIP_WAITING" });
    else location.reload();
  }
}
