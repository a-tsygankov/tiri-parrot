// Phone and installed-app (PWA) helpers. Pure where possible so they can be tested
// in Node; the browser objects are passed in.
import type { Status } from "./types.js";

/** Token alphabet produced by the server (secrets.token_urlsafe). */
const TOKEN_RE = /^[A-Za-z0-9_-]{16,128}$/;

/**
 * Accept what an owner is likely to paste into the installed app: the bare
 * token, or the whole link the server printed (".../#token=abc").
 */
export function parseTokenInput(text: string): string | null {
  const t = text.trim();
  if (TOKEN_RE.test(t)) return t;
  const hashAt = t.indexOf("#");
  if (hashAt < 0) return null;
  const value = new URLSearchParams(t.slice(hashAt + 1)).get("token");
  return value && TOKEN_RE.test(value) ? value : null;
}

/** Keep the screen on while the robot may move or is waiting for the hold. */
export function wantsWakeLock(s: Status | null): boolean {
  if (!s) return false;
  return s.safety.state === "armed" || s.session.preflight_deadline_s !== null || s.behavior.rearm_pending_s !== null;
}

export interface DisplayModeEnv {
  matchMedia?: (q: string) => { matches: boolean };
  navigator?: { standalone?: boolean };
}

/** True when running as an installed app (Android/desktop standalone, iOS home screen). */
export function isStandalone(env: DisplayModeEnv): boolean {
  if (env.navigator?.standalone === true) return true;
  return env.matchMedia?.("(display-mode: standalone)").matches === true;
}

export interface WakeLockSentinelLike {
  release(): Promise<void>;
  addEventListener(type: "release", fn: () => void): void;
}
export interface WakeLockLike {
  request(type: "screen"): Promise<WakeLockSentinelLike>;
}

/**
 * Holds a screen wake lock while `want(true)` and lets it go on `want(false)`.
 * Browsers drop the lock when the page is hidden; calling `want(true)` again on
 * return re-requests it. Failures are ignored: a sleeping screen hides the page,
 * the deadman releases and the robot stops, which is safe, only annoying.
 */
export class WakeLockKeeper {
  private sentinel: WakeLockSentinelLike | null = null;
  private pending = false;
  private wanted = false;

  constructor(private readonly api: WakeLockLike | undefined) {}

  get active(): boolean {
    return this.sentinel !== null;
  }

  want(on: boolean): void {
    this.wanted = on;
    if (!this.api) return;
    if (on && !this.sentinel && !this.pending) {
      this.pending = true;
      this.api.request("screen").then((s) => {
        this.pending = false;
        if (!this.wanted) {
          void s.release().catch(() => {});
          return;
        }
        this.sentinel = s;
        s.addEventListener("release", () => { if (this.sentinel === s) this.sentinel = null; });
      }, () => { this.pending = false; });
    } else if (!on && this.sentinel) {
      const s = this.sentinel;
      this.sentinel = null;
      void s.release().catch(() => {});
    }
  }
}

/** Short haptic cue where supported (Android); silently does nothing elsewhere. */
export function buzz(nav: { vibrate?: (p: number | number[]) => boolean } | undefined, pattern: number | number[]): void {
  try {
    nav?.vibrate?.(pattern);
  } catch {
    // some browsers throw when vibration is blocked; it is only a cue
  }
}
