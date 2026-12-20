// Pure presentation helpers. No DOM access, so they run under node --test.
import type { AppEvent, BenchStatus, Interlocks, SessionSummary, Status } from "./types.js";

export const STALE_AFTER_MS = 1000;
export const LOW_BATTERY_PCT = 30;

const REASONS: Record<string, string> = {
  "emergency-stop": "Stopped by the owner",
  "interlock": "Interlock: hold released, link lost or battery low",
  "stale-observation": "Camera data too old",
  "unknown-cat": "Cat position unknown",
  "freeze-for-catch": "Cat close: frozen for the catch",
  "catch-envelope": "Cat inside the catch envelope",
  "blocked-path": "Retreat path blocked",
  "intent-out-of-bounds": "Behavior asked for too much speed",
  "timeout": "Session time limit reached",
  "clock-regression": "Clock went backwards",
  "invalid-clock": "Invalid clock reading",
  "deadman-not-engaged": "Hold-to-play was not pressed in time",
  "session-ended": "Session ended",
  "owner-ended": "Ended by the owner",
  "motion-without-cat": "Behavior tried to move with no cat in view",
  "burst-too-long": "Behavior asked for too long a burst",
  "cat-too-close": "Cat too close to start",
  "already-armed": "Session already armed",
  "latched": "Stopped (latched)",
};

/** Plain-words stop reason; unknown codes are returned verbatim. */
export function describeReason(reason: string | null | undefined): string {
  if (!reason) return "";
  if (reason.startsWith("robot-gate-")) {
    const inner = reason.slice("robot-gate-".length);
    if (inner === "timeout") return "Bench robot: 60 s bench session limit reached";
    if (inner === "interlock") return "Bench robot: hold released, robot link lost or robot battery low";
    if (inner === "stale-observation") return "Bench robot: no data from the robot";
    return `Bench robot: ${REASONS[inner] ?? inner}`;
  }
  return REASONS[reason] ?? reason;
}

const STATES: Record<string, string> = {
  idle: "Idle",
  preflight: "Waiting for hold-to-play",
  invite: "Inviting",
  observe: "Watching",
  retreat: "Retreating",
  pause: "Pausing",
  freeze: "Frozen",
  caught: "Caught!",
  cooldown: "Cooling down",
  ended: "Ended",
  fault: "Stopped",
};

const INTENTS: Record<string, string> = {
  burst: "retreat burst",
  "skitter-step": "skitter step",
  "skitter-gap": "still between steps",
  "pounce-freeze": "frozen: cat pounced",
  "invite-wiggle": "inviting wiggle",
  "invite-wait": "waiting to invite",
  "cat-close": "frozen: cat close",
  "holding-freeze": "holding still",
  "path-blocked": "frozen: path blocked",
  "cat-unknown": "frozen: cat unknown",
  watching: "watching",
  "no-cat": "no cat in view",
  pause: "pausing",
  cooldown: "cooling down",
};

/** Plain words for a behavior intent reason (Decision.proposed.reason); unknown ones pass through. */
export function describeIntent(reason: string): string {
  return INTENTS[reason] ?? reason;
}

/** Title-case label for a game mode name. */
export function modeLabel(name: string | null | undefined): string {
  if (!name) return "—";
  if (name === "prey") return "Mouse";
  return name.charAt(0).toUpperCase() + name.slice(1);
}

/** Header badge for the server's status.source. */
export function describeSource(source: string): string {
  if (source === "simulator") return "SIMULATION";
  if (source === "robot-bench") return "BENCH ROBOT · WHEELS UP · SIMULATED CAT";
  return source.toUpperCase();
}

/** Simulator faults apply to the simulated world, which bench mode also uses for the cat. */
export function hasSimFaults(source: string): boolean {
  return source === "simulator" || source === "robot-bench";
}

export function describeState(state: string): string {
  return STATES[state] ?? state;
}

export type BatteryLevel = "unknown" | "low" | "mid" | "ok";

export function batteryLevel(pct: number | null): BatteryLevel {
  if (pct === null || !Number.isFinite(pct)) return "unknown";
  if (pct < LOW_BATTERY_PCT) return "low";
  if (pct < 50) return "mid";
  return "ok";
}

export function isStale(receivedAtMs: number | null, nowMs: number): boolean {
  return receivedAtMs === null || nowMs - receivedAtMs > STALE_AFTER_MS;
}

export interface InterlockView {
  key: keyof Interlocks;
  label: string;
  ok: boolean;
}

const INTERLOCK_LABELS: [keyof Interlocks, string][] = [
  ["owner", "Owner hold"],
  ["link", "Robot link"],
  ["battery", "Battery"],
  ["fresh_observation", "Camera fresh"],
  ["path_clear", "Path clear"],
];

export function interlockViews(i: Interlocks): InterlockView[] {
  return INTERLOCK_LABELS.map(([key, label]) => ({ key, label, ok: i[key] === true }));
}

export function fmtNumber(value: number | null | undefined, digits: number, unit: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)} ${unit}`;
}

export function fmtDuration(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "—";
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** ws:// or wss:// URL for the API socket, relative to the page. */
export function wsUrl(loc: { protocol: string; host: string }): string {
  return `${loc.protocol === "https:" ? "wss:" : "ws:"}//${loc.host}/api/v1/ws`;
}

/** Read and remove `token` from a URL fragment like "#token=abc". */
export function takeTokenFromHash(hash: string): { token: string | null; rest: string } {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const token = params.get("token");
  params.delete("token");
  const rest = params.toString();
  return { token: token && token.length > 0 ? token : null, rest: rest ? `#${rest}` : "" };
}

export function describeEvent(e: AppEvent): string {
  const d = e.detail;
  switch (e.kind) {
    case "stop": return `STOP: ${describeReason(String(d["reason"] ?? ""))}`;
    case "session-start": return `Session armed (seed ${String(d["seed"] ?? "?")})`;
    case "session-end": return `Session ended${d["reason"] ? `: ${describeReason(String(d["reason"]))}` : ""}`;
    case "deadman-engaged": return "Hold-to-play engaged, session running";
    case "state-change": return `State → ${describeState(String(d["to"] ?? ""))}`;
    case "fault": return `Sim fault ${String(d["kind"])} ${d["active"] ? "on" : "off"}`;
    case "rearm": return "Rearmed after catch";
    case "sound": return d["action"] === "play" ? `Sound: ${String(d["clip"])}` : "Sound stopped";
    case "sound-setting": return `Sound ${d["muted"] ? "muted" : "on"}${d["reason"] ? ` (${String(d["reason"])})` : ""}`;
    case "arm-refused": return `Preflight refused: ${describeReason(String(d["reason"] ?? ""))}`;
    case "server-start": return "Server started";
    default: return e.kind;
  }
}

/** True when the arm button should be enabled. */
/** Why play preflight refused to start, for the hold-to-play hint. */
export function describeRefusal(reason: string | null): string {
  return reason ? `Can't start yet: ${describeReason(reason).toLowerCase()}. Keep holding.` : "";
}

export function describeCat(status: string, distance: number | null, closing: number | null): string {
  if (status === "present" && distance !== null) {
    const trend = closing === null || Math.abs(closing) < 0.05 ? "" : closing > 0 ? ", approaching" : ", moving away";
    return `${distance.toFixed(2)} m${trend}`;
  }
  return status === "absent" ? "not in view" : "unknown";
}

export function describeSoundBackend(backend: string): string {
  switch (backend) {
    case "browser": return "plays on devices that opt in below";
    case "aplay": return "plays on the server's speaker";
    case "none": return "no output (cues only)";
    default: return backend;
  }
}

/** Clip URLs come from the server's sound events; only same-origin allowlist paths are played. */
export function isAllowedSoundUrl(url: unknown): url is string {
  return typeof url === "string" && /^\/api\/v1\/sounds\/[a-z]+-\d+\.wav$/.test(url);
}

export function canArm(s: Status | null, authenticated: boolean): boolean {
  if (!s || !authenticated) return false;
  return s.safety.state !== "armed";
}

/** End is possible while a session exists and has not ended (including after a catch). */
export function canEnd(s: Status): boolean {
  return s.session.id !== null && !["idle", "ended"].includes(String(s.behavior.state)) &&
    (s.safety.state === "armed" || s.behavior.can_rearm);
}

/** Robot card lines for bench mode; null hides them. Missing robot reports read "not reported". */
export function benchViews(b: BenchStatus | null | undefined): Record<string, string> | null {
  if (!b) return null;
  const pct = (v: number | null) => (v === null ? "not reported" : `${v} %`);
  return {
    "bench-cmd": `${b.command_percent} %`,
    "bench-motor": pct(b.motor_percent),
    "bench-posture": b.posture ?? "not reported",
    "bench-alert": b.alert ?? "not reported",
    "bench-kinds": String(b.event_kinds),
  };
}

export interface SessionRow {
  id: string;
  when: string;
  length: string;
  outcome: string;
  href: string;
}

const SESSION_ID = /^s-\d{8}-\d{6}-[0-9a-f]{4}$/;

/** One line per past session; ids that do not look like server ids are dropped. */
export function sessionRows(list: SessionSummary[], timeZone?: string): SessionRow[] {
  const rows: SessionRow[] = [];
  for (const s of list) {
    if (!SESSION_ID.test(s.id)) continue;
    const when = s.started_at === null ? "—" : new Date(s.started_at * 1000).toLocaleString(undefined, {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", ...(timeZone ? { timeZone } : {}),
    });
    const length = s.started_at !== null && s.ended_at !== null ? fmtDuration(Math.max(0, s.ended_at - s.started_at)) : "—";
    const firstStop = s.stops.find((r) => r) ?? null;
    const outcome = describeReason(firstStop ?? s.end_reason) || "No stop recorded";
    const mode = s.mode ? ` · ${modeLabel(s.mode)}` : "";
    rows.push({ id: s.id, when, length: length + mode, outcome, href: `/api/v1/sessions/${s.id}.jsonl` });
  }
  return rows;
}
