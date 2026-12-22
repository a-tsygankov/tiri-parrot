// What the player shows, worked out from a recording. No page access here, so node can test it.
import { eventText, stopText } from "./explain.js";
import { modelName, percent, reasonText } from "./recordings-text.js";
import type { SceneInput } from "./draw.js";
import type { Counts, Detail, Mark, ResultLine, Run, TraceLine } from "./types.js";

export const GAP_S = 2; // the camera paused, or parts in between were deleted
const SETTLED_S = 1; // shorter appearances and losses are flicker, not events

export interface Picture { t: number; clip: string; i: number }
export interface PlayerEvent { t: number; kind: "cat" | "robot" | "stop" | "mark" | "settings"; title: string }
export interface Band { from: number; to: number; value: string }

export function pictures(detail: Detail): Picture[] {
  return detail.clips.flatMap((c) => c.times.map((t, i) => ({ t, clip: c.id, i })));
}

/** Position of the last entry at or before t, or -1. `times` ascends. */
export function lastAt<T>(list: readonly T[], t: number, time: (x: T) => number): number {
  let low = 0, high = list.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (time(list[middle]!) <= t) low = middle + 1;
    else high = middle;
  }
  return low - 1;
}

export function nearest<T>(list: readonly T[], t: number, time: (x: T) => number): number {
  const i = lastAt(list, t, time);
  if (i < 0) return 0;
  return i + 1 < list.length && time(list[i + 1]!) - t < t - time(list[i]!) ? i + 1 : i;
}

/** One run's results, tied to the pictures they belong to. */
export class RunView {
  readonly results: ResultLine[];
  readonly lines: TraceLine[]; // in order of time
  readonly states: Band[];
  readonly name: string;
  private readonly byPicture = new Map<number, ResultLine>();

  constructor(readonly run: Detail["runs"][number], private readonly shots: readonly Picture[]) {
    this.name = runName(run);
    this.lines = [...run.lines].sort((a, b) => a.t - b.t);
    this.states = this.bands();
    this.results = this.lines.filter((x): x is ResultLine => x.kind === "result").sort((a, b) => a.picture_t - b.picture_t);
    for (const r of this.results) if (shots.length) this.byPicture.set(nearest(shots, r.picture_t, (p) => p.t), r);
  }

  /** The result for a picture. When it was not analysed: the last one before it, and how much older that is. */
  at(picture: number): { result: ResultLine; own: boolean; behind_s: number } | null {
    const own = this.byPicture.get(picture), t = this.shots[picture]?.t;
    if (t === undefined) return null;
    if (own) return { result: own, own: true, behind_s: 0 };
    const last = this.results[lastAt(this.results, t, (r) => r.picture_t)];
    return last && t - last.picture_t <= GAP_S ? { result: last, own: false, behind_s: t - last.picture_t } : null;
  }

  analysed(picture: number): boolean {
    return this.byPicture.has(picture);
  }

  /** The nearest analysed picture after (or before) this one. */
  nextAnalysed(picture: number, direction: 1 | -1): number | null {
    for (let i = picture + direction; i >= 0 && i < this.shots.length; i += direction) if (this.byPicture.has(i)) return i;
    return null;
  }

  /** What the robot was doing at t; null while play was off. */
  stateAt(t: number): string | null {
    const band = this.states[lastAt(this.states, t, (x) => x.from)];
    return band && t <= band.to ? band.value : null;
  }

  private bands(): Band[] {
    const out: Band[] = [];
    for (const x of this.lines) {
      const off = x.kind === "log" && x.event === "session" && x.text === "play switched off";
      if (x.kind !== "decision" && !off) continue;
      const last = out.at(-1);
      if (x.kind === "decision" && x.again && last?.to === Infinity && last.value === x.state) continue;
      if (last && last.to > x.t) last.to = x.t;
      if (x.kind === "decision") out.push({ from: x.t, to: Infinity, value: x.state });
    }
    return out;
  }
}

/** The top view for a picture, or null when the recording does not say where the robot was. */
export function sceneAt(view: RunView, picture: number, t: number): SceneInput | null {
  const r = view.at(picture)?.result, s = view.run.scene;
  if (r?.offset_m === undefined) return null;
  const state = view.stateAt(t);
  return { config: s.config, limits: { catch_envelope_m: s.catch_envelope_m }, robot: { offset_m: r.offset_m }, settings: { room_m: s.room_m },
    play: { decision: state === null ? null : { state } }, cat_status: r.status,
    observation: { distance_m: r.distance_m, closing_speed_mps: r.closing_speed_mps, bearing_deg: r.bearing_deg ?? null } };
}

const FIXED = "Fixed 60 %"; // the built-in set without rules, not worth a mention

export function runName(run: Run): string {
  if (run.id === "live") return `Live, ${modelName(run.model)}${run.rules && run.rules !== FIXED ? `, ${run.rules}` : ""}`;
  const how = run.every ? "every picture" : "at live speed";
  return `${modelName(run.model)}, ${run.reused ? "same finds" : how}${run.current ? ", other settings" : ""}${run.rules && run.rules !== FIXED ? `, ${run.rules}` : run.reused ? ", fixed limit" : ""}`;
}

const STATE_EVENTS: Record<string, string> = {
  retreat: "Robot runs away", caught: "Cat caught the robot", invite: "Robot invites the cat", freeze: "Robot freezes",
};

/** Stretches with and without a cat, leaving out those too short to matter. */
function settled(results: readonly ResultLine[]): { from: number; found: boolean }[] {
  const out: { from: number; to: number; found: boolean }[] = [];
  for (const r of results) {
    const last = out.at(-1);
    if (last && r.picture_t - last.to <= GAP_S) last.to = r.picture_t;
    if (!last || last.found !== r.found || r.picture_t > last.to) out.push({ from: r.picture_t, to: r.picture_t, found: r.found });
  }
  return out.filter((x) => x.to - x.from >= SETTLED_S);
}

/** The main events of one run, plus the marks of the recording, in order of time. */
export function events(view: RunView, marks: readonly Mark[]): PlayerEvent[] {
  const out: PlayerEvent[] = [];
  let seen = false;
  for (const x of settled(view.results)) {
    if (x.found !== seen) out.push({ t: x.from, kind: "cat", title: x.found ? "Cat found" : "Cat no longer found" });
    seen = x.found;
  }
  for (const x of view.lines) {
    if (x.kind === "error") out.push({ t: x.t, kind: "stop", title: "Recognition failed" });
    if (x.kind !== "decision" || x.again) continue;
    const title = STATE_EVENTS[x.state];
    if (x.stop_cause && x.state !== "caught") out.push({ t: x.t, kind: "stop", title: `Robot stops: ${stopText(x.stop_cause)}` });
    else if (title) out.push({ t: x.t, kind: "robot", title });
  }
  const said = new Set<string>();
  for (const m of marks) {
    const key = `${m.reason} ${m.t}`; // neighbouring parts repeat a mark as context
    if (said.has(key)) continue;
    said.add(key);
    out.push({ t: m.t, kind: "mark", title: `Marked: ${reasonText(m.reason)}` });
  }
  return out.sort((a, b) => a.t - b.t);
}

export function log(view: RunView): { t: number; text: string }[] {
  return view.lines.flatMap((x) => (x.kind === "log" ? [{ t: x.t, text: eventText(x.event, x.text) }] : []));
}

/** Pauses in the pictures: the camera was off, or the parts are deleted. */
export function holes(shots: readonly Picture[]): Band[] {
  return shots.flatMap((p, i) => (i && p.t - shots[i - 1]!.t > GAP_S ? [{ from: shots[i - 1]!.t, to: p.t, value: "hole" }] : []));
}

/** Whether the cat counted: for sure, or because of a recognition rule. */
export const counted = (r: ResultLine): boolean => r.status === "present" || r.status === "likely";

/** What later pictures said about a find that had to wait. Only a recording knows this; the robot does not see ahead.
 *  "No" does not mean that there was no cat: it can also have hidden. Null: it did not wait, or the recording ends. */
export function confirmedLater(view: RunView, r: ResultLine): boolean | null {
  if (!r.verdict?.waits) return null;
  const next = view.results.slice(view.results.indexOf(r) + 1).find((x) => !x.verdict?.waits);
  return next ? next.status === "present" : null;
}

export interface RuleChange { t: number; pictures: number; before: string; after: string; rule: string }

/** Where the rules of a run changed the result, one entry for each stretch with the same change. */
export function ruleChanges(view: RunView): RuleChange[] {
  const out: RuleChange[] = [];
  let open = false;
  for (const r of view.results) {
    const v = r.verdict, rule = v?.accepted ?? v?.blocked ?? v?.waits;
    const changed = Boolean(v?.before && v.after && v.before !== v.after), last = out.at(-1);
    if (!changed) { open = false; continue; }
    // a dropped find names no rule: the wait before it ended
    const now = { t: r.picture_t, pictures: 1, before: v!.before!, after: v!.after!, rule: rule ?? "next_picture" };
    if (open && last && last.rule === now.rule && last.before === now.before && last.after === now.after) last.pictures++;
    else out.push(now);
    open = true;
  }
  return out;
}

/** Stretches of at least 0.4 s where only one of two runs found the cat, longest first.
 *  With the same model on both sides the finds are the same, so what counted is compared. */
export function differences(a: RunView, b: RunView, shots: readonly Picture[]): { t: number; seconds: number; only: "a" | "b" }[] {
  const out: { t: number; seconds: number; only: "a" | "b" }[] = [];
  const seen = a.run.model === b.run.model ? counted : (r: ResultLine): boolean => r.found;
  let open: { t: number; only: "a" | "b" } | null = null, before = 0;
  const close = (t: number): void => {
    if (open !== null && t - open.t >= 0.4) out.push({ t: open.t, seconds: t - open.t, only: open.only });
    open = null;
  };
  shots.forEach((p, i) => {
    const [p1, p2] = [a.at(i)?.result, b.at(i)?.result], [x, y] = [p1 && seen(p1), p2 && seen(p2)];
    const only = x === undefined || y === undefined || x === y ? null : x ? "a" : "b";
    if (open !== null && (only !== open.only || p.t - before > GAP_S)) close(p.t - before > GAP_S ? before : p.t);
    if (only !== null && open === null) open = { t: p.t, only };
    before = p.t;
  });
  close(before);
  return out.sort((p, q) => q.seconds - p.seconds);
}

/** Rows of the comparison: a title, then one cell a run. */
export function comparison(runs: readonly Run[], frames: number): [string, ...string[]][] {
  const row = (title: string, cell: (c: Counts, r: Run) => string): [string, ...string[]] => [title, ...runs.map((r) => cell(r.summary, r))];
  const played = (c: Counts, v: number): string => (c.played ? String(v) : "never started");
  const share = (n: number | null | undefined, c: Counts): string => (n == null ? "not counted" : c.analysed ? percent(n / c.analysed) : "none");
  return [
    row("Cat found", (c) => (c.analysed ? percent(c.found / c.analysed) : "none")),
    row("Sure enough to play", (c) => share(c.sure, c)),
    row("Likely, robot holds still", (c) => share(c.likely, c)),
    ...(runs.some((r) => r.summary.confirmed || r.summary.unconfirmed)
      ? [row("New finds confirmed by the next picture", (c) => (c.confirmed == null || c.unconfirmed == null ? "not counted"
          : c.confirmed + c.unconfirmed ? `${c.confirmed} of ${c.confirmed + c.unconfirmed}` : "did not wait"))] : []),
    row("Average confidence", (c) => (c.found ? percent(c.confidence_sum / c.found) : "none")),
    row("Pictures analysed", (c) => `${c.analysed} of ${frames}`),
    row("Times the cat was lost", (c) => String(c.lost)),
    row("Recognition time", (c) => (c.ms === null ? "none" : `${c.ms} ms`)),
    row("Robot ran away", (c) => played(c, c.runs)),
    row("Robot was caught", (c) => played(c, c.caught)),
    row("Safety stops", (c) => played(c, c.stops)),
  ];
}

/** Confidence of the cat box, or null when this model saw none. */
export const confidence = (r: ResultLine): number | null => (r.boxes.length ? r.best : null);

/** The part of the time line around the playhead, kept inside the recording. */
export function around(t: number, width: number, start: number, end: number): [number, number] {
  if (end - start <= width) return [start, Math.max(end, start + 0.1)];
  const from = Math.min(Math.max(start, t - width / 2), end - width);
  return [from, from + width];
}
