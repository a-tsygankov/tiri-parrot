// Words for the recordings panel. No page access here, so node can test it.
import type { Clip, CompareReport, Mark, Metrics, Recording } from "./types.js";

const REASONS: Record<string, string> = {
  "kept": "you kept it", "good": "you said: correct", "missed": "you said: missed the cat", "false": "you said: not a cat",
  "caught": "caught the robot", "lost-cat": "lost sight of the cat", "two-cats": "two cats", "fast-cat": "fast approach",
  "unsure": "recognition flickered", "recognition-failed": "recognition failed",
};

export function clock(seconds: number): string {
  const s = Math.floor(seconds), minutes = Math.floor(s / 60);
  const rest = `${minutes % 60}:${String(s % 60).padStart(2, "0")}`;
  return minutes < 60 ? rest : `${Math.floor(minutes / 60)}:${rest.padStart(5, "0")}`;
}

export const size = (bytes: number): string =>
  bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;

/** Distinct reasons in order of appearance. */
export function reasons(marks: Mark[]): string[] {
  return [...new Set(marks.map((m) => REASONS[m.reason] ?? m.reason))];
}

export function expiry(clip: Clip, now: number): string {
  if (clip.expires_at === null) return "kept until you delete it";
  const days = (clip.expires_at - now) / 86400;
  if (days <= 0) return "about to be deleted";
  if (days < 1) return "deleted within a day";
  return `deleted in ${Math.round(days)} ${Math.round(days) === 1 ? "day" : "days"}`;
}

export function summary(r: Recording): string {
  const kept = r.clips.filter((c) => c.keep).length, marked = r.clips.filter((c) => !c.keep && c.marks.length).length;
  const parts = [clock(r.duration_s), size(r.bytes)];
  if (kept === r.clips.length) parts.push("kept");
  else {
    if (kept) parts.push(`${kept} of ${r.clips.length} parts kept`);
    if (marked) parts.push(`${marked} marked as unusual`);
  }
  return parts.join(", ");
}

const NAMES: Record<string, string> = {
  detector: "recognition model", mode: "game", max_age_s: "oldest usable result", room_m: "room behind the robot",
  parrot: "Parrot camera", parrot_fov_deg: "Parrot view", parrot_blur_px: "Parrot blur", parrot_poor_light: "Parrot poor light",
  parrot_jpeg_quality: "Parrot JPEG quality", parrot_fps: "Parrot pictures a second", parrot_delay_ms: "Parrot Wi-Fi delay",
  parrot_loss: "Parrot lost pictures",
};
const plain = (v: unknown): string => (v === true ? "on" : v === false ? "off" : v == null ? "not set" : String(v));

export function changes(report: CompareReport): string {
  if (report.same) return "Your settings are the ones it was recorded with, so there is nothing to compare. Change a setting, then compare again.";
  let list = Object.entries(report.changed);
  if (report.changed["parrot"] === undefined && report.parrot_off) list = list.filter(([k]) => !k.startsWith("parrot_"));
  if (!list.length) return "Only details of the Parrot camera changed, and it is off on both sides.";
  return "Changed: " + list.map(([k, [a, b]]) => `${NAMES[k] ?? k} from ${plain(a)} to ${plain(b)}`).join(", ") + ".";
}

const percent = (v: number | null): string => (v === null ? "none" : `${Math.round(v * 100)}%`);

/** Rows of the comparison: title, then recorded live, recorded settings, current settings. */
export function table(report: CompareReport): [string, string, string, string][] {
  const { original, first, second } = report.columns;
  // in a replay play is always on, but a session starts only once the cat is seen at least 1.5 m away
  const played = (m: Metrics, v: number): string => (m.played ? String(v) : m === original ? "play was off" : "never started");
  const row = (title: string, cell: (m: Metrics) => string): [string, string, string, string] =>
    [title, cell(original), cell(first), cell(second)];
  const rows = [
    row("Pictures with the cat found", (m) => percent(m.found_share)),
    row("Average confidence", (m) => percent(m.confidence)),
    row("Time the cat's position was known", (m) => percent(m.known_share)),
    row("Times the cat was lost", (m) => String(m.lost)),
    row("Recognition time", (m) => (m.detect_ms === null ? "none" : `${m.detect_ms} ms`)),
    row("Robot ran away", (m) => played(m, m.runs)),
    row("Robot was caught", (m) => played(m, m.caught)),
    row("Safety stops", (m) => played(m, Object.values(m.stops).reduce((a, b) => a + b, 0))),
  ];
  if (first.labels + second.labels > 0) rows.unshift(row("Agrees with your marks", (m) => `${m.labels_right} of ${m.labels}`));
  return rows;
}
