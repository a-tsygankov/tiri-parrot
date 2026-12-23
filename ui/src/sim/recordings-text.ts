// Words for the recordings panel. No page access here, so node can test it.
import type { Clip, Counts, Mark, Recording } from "./types.js";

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

/** Seconds with tenths, for exact places. */
export const exact = (seconds: number): string => `${clock(seconds)}.${Math.floor((seconds % 1) * 10 + 1e-6)}`;

export const percent = (v: number): string => `${Math.round(v * 100)}%`;

const MODELS: Record<string, string> = { "rtdetr": "RT-DETR", "rfdetr-nano": "RF-DETR Nano", "yolox-tiny": "YOLOX Tiny", "yolox-nano": "YOLOX Nano" };
export const modelName = (id: string): string => MODELS[id] ?? id;
export const reasonText = (reason: string): string => REASONS[reason] ?? reason;

/** Distinct reasons in order of appearance. */
export function reasons(marks: Mark[]): string[] {
  return [...new Set(marks.map((m) => reasonText(m.reason)))];
}

export function expiry(clip: { expires_at: number | null }, now: number): string {
  if (clip.expires_at === null) return "kept until you delete it";
  const days = (clip.expires_at - now) / 86400;
  if (days <= 0) return "about to be deleted";
  if (days < 1) return "deleted within a day";
  return `deleted in ${Math.round(days)} ${Math.round(days) === 1 ? "day" : "days"}`;
}

/** Where the pictures came from, when it was not the laptop's own camera. */
export const sourceName = (source: string): string | null =>
  source === "phone" ? "iPhone" : source === "robot" ? "Robot camera" : null;

const many = (n: number, one: string, more = `${one}s`): string => `${n} ${n === 1 ? one : more}`;

/** The size of a recording and what will happen to it. */
export function summary(r: Recording): string {
  const kept = r.clips.filter((c) => c.keep).length, marked = r.clips.filter((c) => !c.keep && c.marks.length).length;
  const parts = [clock(r.duration_s), many(r.frames, "picture"), size(r.bytes)];
  if (kept === r.clips.length) parts.push("kept");
  else {
    if (kept) parts.push(`${kept} of ${r.clips.length} parts kept`);
    if (marked) parts.push(`${marked} marked as unusual`);
  }
  return parts.join(", ");
}

/** What was recognised, in a few words. */
export function counts(c: Counts): string {
  if (!c.analysed) return "nothing analysed";
  const parts = [c.found ? `cat in ${percent(c.found / c.analysed)} of ${many(c.analysed, "analysed picture")}` : `no cat in ${many(c.analysed, "analysed picture")}`];
  if (c.found) parts.push(`${percent(c.confidence_sum / c.found)} sure on average`);
  if (c.lost) parts.push(`lost ${many(c.lost, "time")}`);
  if (c.played) parts.push(`robot ran ${many(c.runs, "time")}`, `caught ${many(c.caught, "time")}`, many(c.stops, "safety stop"));
  return parts.join(", ");
}

/** The parts with the clearest cat, best first; without any cat, the middle of the recording. */
export function best(r: Recording, limit: number): { clip: Clip; i: number; label: string }[] {
  const found = r.clips.filter((c) => c.summary.best !== null)
    .sort((a, b) => b.summary.best!.confidence - a.summary.best!.confidence || b.summary.best!.area - a.summary.best!.area)
    .slice(0, limit).map((clip) => ({ clip, i: clip.summary.best!.i, label: `cat ${percent(clip.summary.best!.confidence)}` }));
  const middle = r.clips[Math.floor(r.clips.length / 2)];
  if (found.length || !middle?.frames) return found;
  return [{ clip: middle, i: Math.floor(middle.frames / 2), label: "no cat found" }];
}

const NAMES: Record<string, string> = {
  mode: "game", max_age_s: "oldest usable result", room_m: "room behind the robot",
  parrot: "Parrot camera", parrot_fov_deg: "Parrot view", parrot_blur_px: "Parrot blur", parrot_poor_light: "Parrot poor light",
  parrot_jpeg_quality: "Parrot JPEG quality", parrot_fps: "Parrot pictures a second", parrot_delay_ms: "Parrot Wi-Fi delay",
  parrot_loss: "Parrot lost pictures",
};
const plain = (v: unknown): string => (v === true ? "on" : v === false ? "off" : v == null ? "not set" : String(v));

/** Settings of a rerun that differ from the recorded ones. Parrot details matter only while it is on. */
export function changes(changed: Record<string, [unknown, unknown]>, parrot: boolean): string {
  return Object.entries(changed).filter(([k]) => !k.startsWith("rule_")).filter(([k]) => k === "parrot" || parrot || !k.startsWith("parrot_"))
    .map(([k, [a, b]]) => `${NAMES[k] ?? k} from ${plain(a)} to ${plain(b)}`).join(", ");
}
