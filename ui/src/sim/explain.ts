// Turns one simulator state into words: what was seen, which rule won, what the
// safety gate said. The winning rule always comes from the reason the play logic
// reported; this file never decides anything itself.
import type { Comparison, RulePart, SimState, Verdict } from "./types.js";

export interface Rule { id: string; title: string; detail: string; chosen: boolean }
export interface Check { id: string; title: string; detail: string; ok: boolean }
export type Tone = "ok" | "warn" | "bad" | "idle";
export interface Stage { title: string; value: string; detail: string; tone: Tone }

const RULE_OF_REASON: Record<string, string> = {
  "cat-unknown": "unknown", "cat-likely": "likely", "no-cat": "absent", "cat-close": "close", "pounce-freeze": "pounce",
  "holding-freeze": "holding", "path-blocked": "blocked", "burst": "flee", "skitter-step": "flee",
  "pause": "pause", "skitter-gap": "pause", "invite-wiggle": "invite", "invite-wait": "invite",
  "watching": "watch", "session-ending": "ending", "cooldown": "ending", "cooldown-complete": "ending",
  "cat-disengaged": "ending", "ended": "ending",
};

const STOPS: Record<string, string> = {
  "unknown-cat": "lost sight of the cat",
  "stale-observation": "the last camera result is too old",
  "interlock": "a safety switch is off (link, owner or battery)",
  "catch-envelope": "the cat caught it",
  "blocked-path": "something is in the way",
  "timeout": "the session time is up",
  "session-ended": "the session is over",
};

const REFUSALS: Record<string, string> = {
  "unknown-cat": "waiting to see the cat",
  "stale-observation": "waiting for a fresh camera result",
  "interlock": "waiting: a safety switch is off",
  "cat-too-close": "waiting for the cat to be at least 1.5 m away",
};

const FAILED: Record<string, string> = {
  age: "camera result too old", known: "cat position unknown", envelope: "cat has caught it",
  owner: "owner let go", link: "link down", battery: "battery low", path: "no room to retreat",
};

export const metres = (v: number | null | undefined): string => (v == null ? "?" : `${v.toFixed(2)} m`);
const percent = (v: number): string => `${Math.round(v * 100)}%`;

export function stopText(cause: string): string {
  return STOPS[cause] ?? cause.replaceAll("-", " ");
}

/** What the worse camera costs, in one line. */
export function comparisonText(c: Comparison): string {
  if (c.pictures === 0) return "Comparing starts with the next picture.";
  const side = (found: number, sum: number): string => `${found} of ${c.pictures} (average ${percent(sum / c.pictures)} sure)`;
  return `Cat found on the clean picture: ${side(c.clean_found, c.clean_confidence)}. ` +
    `On the Parrot picture: ${side(c.parrot_found, c.parrot_confidence)}.`;
}

/** How sure the model had to be of the newest picture, and which rule said so. */
export function verdictText(v: Verdict | null, parts: readonly RulePart[], normal: number): string {
  if (v === null) return "No picture judged yet.";
  const title = (id: string): string => parts.find((p) => p.id === id)?.title ?? id;
  if (v.accepted !== null) {
    return v.limit === 0 ? `Likely the cat, although nothing was found. Rule: ${title(v.accepted)}.`
      : `Likely the cat: ${percent(v.confidence)} sure, ${percent(v.limit)} was enough. Rule: ${title(v.accepted)}.`;
  }
  if (v.blocked !== null) return `Not counted: ${percent(v.confidence)} sure, ${percent(v.limit)} needed. Rule: ${title(v.blocked)}.`;
  if (v.waits) return `New find, ${percent(v.confidence)} sure. Only likely until the next picture shows the cat too. Rule: ${title(v.waits)}.`;
  if (v.confidence >= normal) return `Surely the cat: ${percent(v.confidence)} sure, ${percent(v.limit)} needed.`;
  return v.confidence > 0 ? `Not counted: ${percent(v.confidence)} sure, ${percent(v.limit)} needed.` : "No cat found.";
}

const STATUS: Record<string, string> = { present: "sure", likely: "likely", absent: "not there", unknown: "not counted" };

/** What the rules made of one picture: from what to what, which rule, and what every rule that had a say wanted. */
export function traceText(v: Verdict, parts: readonly RulePart[]): string {
  if (!v.facts || !v.votes) return "";
  const title = (id: string): string => parts.find((p) => p.id === id)?.title ?? id, f = v.facts;
  const rule = v.accepted ?? v.blocked ?? v.waits;
  const change = v.before === v.after ? "Rules changed nothing" : `Rules changed ${STATUS[v.before ?? ""] ?? v.before} to ${STATUS[v.after ?? ""] ?? v.after}`;
  const said = [...new Set(v.votes.map(([id, sure, limit]) => `${title(id)}: ${limit === "wait" ? `${percent(sure)} sure, wait for the next picture`
    : limit === 0 ? "nothing found, still counts" : `${percent(sure)} sure, ${percent(limit)} needed`}`))];
  const known = [f.since_clear !== null && f.clear !== null ? `last clear picture ${f.since_clear.toFixed(2)} s before, ${percent(f.clear)}` : "no clear picture before",
    f.light !== null ? `brightness ${percent(f.light)}` : ""].filter(Boolean).join("; ");
  return `${change}${rule && v.before !== v.after ? ` (${title(rule)})` : ""}. ${said.length ? `${said.join(". ")}. ` : ""}Known: ${known}.`;
}

/** Log line for a simulator event; stop causes and refusals arrive as codes. */
/** The connection to the real robot's camera, in one line. */
export function robotCameraText(s: SimState): string {
  const r = s.robot_camera, battery = r.battery === null ? "" : ` Battery ${r.battery}%.`;
  switch (r.state) {
    case "off": return "Not connected.";
    case "connecting": return `Connecting to ${r.address}.`;
    case "waiting": return `Connected, waiting for pictures.${battery}`;
    case "lost": return "Not connected, trying again every few seconds.";
    case "live": {
      const all = r.pictures + r.incomplete;
      return `Connected, ${s.rates.camera_fps} pictures a second, ${percent(r.incomplete / Math.max(1, all))} lost.${battery}`;
    }
  }
}

export function eventText(kind: string, text: string): string {
  if (kind === "waiting") return REFUSALS[text] ?? text;
  if (kind !== "state") return text;
  const [state, reason] = text.split(": ") as [string, string];
  if (reason === state) return state;
  return STOPS[reason] ? `${state}: ${STOPS[reason]}` : `${state} (${reason.replaceAll("-", " ")})`;
}

function motion(speed: number | null | undefined, approach: number): string {
  if (speed == null) return "speed not known yet";
  if (speed >= approach) return `coming closer at ${speed.toFixed(2)} m/s`;
  if (speed <= -approach) return `moving away at ${(-speed).toFixed(2)} m/s`;
  return "not coming closer";
}

/** Rules in the order the play logic checks them. */
export function rules(s: SimState): Rule[] {
  const c = s.config, d = s.play.decision;
  const winner = d === null || d.latched ? null : RULE_OF_REASON[d.proposed.reason] ?? null;
  const list: [string, string, string][] = [
    ["ending", "Session ending: stay still", `after ${s.play.session_s} s, or no cat for ${c.disengage_s} s`],
    ["unknown", "Cannot tell where the cat is: stop", `below ${percent(s.limits.min_confidence)} sure, or out of view`],
    ["likely", "Cat is only likely: hold still", "a recognition rule accepted a weak picture"],
    ["absent", "No cat around: watch", "only a camera that sees the whole room can say this"],
    ["close", "Cat is close: freeze", `within ${metres(c.freeze_distance_m)}`],
  ];
  if (c.pounce_freeze_mps !== null) {
    list.push(["pounce", "Cat pounces: freeze", `coming at ${c.pounce_freeze_mps.toFixed(2)} m/s or faster`]);
  }
  list.push(
    ["holding", "Still frozen: wait", `until the cat is ${metres(c.freeze_release_m)} away`],
    ["pause", "Just ran: pause", "a random time before the next move"],
    ["blocked", "Wants to run, path blocked: freeze", "no clear way to retreat"],
    ["flee", "Cat approaches: run away", `within ${metres(c.retreat_trigger_m)}, closing at ${c.approach_mps.toFixed(2)} m/s or more`],
    ["invite", "Cat far and calm: wiggle to invite", `beyond ${metres(c.invite_distance_m)}`],
    ["watch", "Otherwise: watch", "stay still"],
  );
  return list.map(([id, title, detail]) => ({ id, title, detail, chosen: id === winner }));
}

export function checks(s: SimState): Check[] {
  const o = s.observation, age = o?.age_s ?? null, distance = o?.distance_m ?? null;
  return [
    { id: "age", title: "Camera result is fresh", ok: age !== null && age <= s.limits.max_age_s,
      detail: age === null ? "no result yet" : `${age.toFixed(2)} s old, limit ${s.limits.max_age_s.toFixed(2)} s` },
    { id: "known", title: "Cat position is known", ok: s.cat_status !== "unknown",
      detail: s.cat_status === "present" ? `${percent(o?.confidence ?? 0)} sure` : s.cat_status === "absent" ? "no cat in the room" : s.cat_status === "likely" ? "likely, so it holds still" : "unknown" },
    { id: "envelope", title: "Cat is not touching the robot", ok: (s.cat_status !== "present" && s.cat_status !== "likely") || (distance ?? 0) > s.limits.catch_envelope_m,
      detail: `caught within ${metres(s.limits.catch_envelope_m)}` },
    { id: "owner", title: "Owner holds the play button", ok: s.interlocks.owner_held, detail: "switch below" },
    { id: "link", title: "Robot link is up", ok: s.interlocks.connected, detail: "switch below" },
    { id: "battery", title: "Battery is charged", ok: s.interlocks.battery_ok, detail: "switch below" },
    { id: "path", title: "Way back is clear", ok: s.interlocks.retreat_clear,
      detail: `${metres(Math.max(0, s.settings.room_m - s.robot.offset_m))} left` },
  ];
}

export function headline(s: SimState): string {
  const o = s.observation, d = s.play.decision;
  if (!s.play.on) {
    if (s.cat_status === "likely") return "Probably still sees the cat, but is not sure.";
    if (s.cat_status === "present") return `Sees the cat ${metres(o?.distance_m)} away. Press Play to let the robot react.`;
    return s.frame === null ? "Pick a camera to begin." : "Looking for a cat.";
  }
  if (s.play.refusal !== null) {
    const why = REFUSALS[s.play.refusal] ?? s.play.refusal;
    return why.charAt(0).toUpperCase() + why.slice(1) + ".";
  }
  if (d === null) return "Starting.";
  if (d.latched) return d.state === "caught" ? "Caught! Waiting for the cat to step back." : `Stopped: ${stopText(d.stop_cause ?? "")}.`;
  const cat = `the cat is ${metres(o?.distance_m)} away, ${motion(o?.closing_speed_mps, s.config.approach_mps)}`;
  switch (RULE_OF_REASON[d.proposed.reason]) {
    case "flee": return `Running away: ${cat}.`;
    case "invite": return d.allowed.speed_mps > 0 ? "Wiggling to get the cat interested." : `Waiting to wiggle: ${cat}.`;
    case "close": case "holding": return `Frozen: ${cat}.`;
    case "likely": return "Holding still: this is probably the cat, but it is not sure.";
    case "pounce": return `Frozen, the cat is pouncing: ${cat}.`;
    case "blocked": return "Frozen: it wants to run but has no room.";
    case "pause": return `Pausing after a run: ${cat}.`;
    case "absent": return "Watching: no cat in the room.";
    case "ending": return "Winding down: the session is ending.";
    default: return `Watching: ${cat}.`;
  }
}

export function stages(s: SimState): Stage[] {
  const o = s.observation, d = s.play.decision, r = s.rates;
  const best = Math.max(0, ...s.detections.map((x) => x.confidence));
  const target = s.tracks.find((t) => t.id === s.target_id);
  const live = r.camera_fps > 0;
  const failed = checks(s).filter((c) => !c.ok);
  return [
    { title: "Camera", value: live ? `${r.camera_fps} fps` : "no picture", tone: live ? "ok" : "bad",
      detail: s.frame ? `${s.frame.width} x ${s.frame.height}${s.settings.parrot ? ", Parrot" : ""}` : "pick a source" },
    { title: "Recognition", value: s.detector_error ? "not running" : s.detections.length ? `cat ${percent(best)}` : "no cat",
      tone: s.detector_error ? "bad" : s.detections.length ? "ok" : "warn",
      detail: r.detect_ms === null ? s.settings.detector : `${r.detect_ms} ms a frame` },
    { title: "Tracking", value: target ? `cat #${target.id}` : "nothing", tone: target ? (target.coasting ? "warn" : "ok") : "idle",
      detail: target ? (target.coasting ? "missed this frame, holding" : target.hits === 1 ? "1 frame" : `${target.hits} frames`) : "" },
    { title: "Cat", value: s.cat_status === "present" ? metres(o?.distance_m) : s.cat_status, tone: s.cat_status === "unknown" ? "bad" : s.cat_status === "likely" ? "warn" : "ok",
      detail: s.cat_status === "present" ? motion(o?.closing_speed_mps, s.config.approach_mps) : o ? `${percent(o.confidence)} sure` : "" },
    { title: "Decision", value: d ? d.state : "off", tone: d ? "ok" : "idle",
      detail: d ? (d.latched ? stopText(d.stop_cause ?? "") : `wants ${d.proposed.speed_mps.toFixed(2)} m/s`) : "press Play" },
    { title: "Safety gate", value: failed.length ? "stop" : "clear", tone: failed.length ? "bad" : "ok",
      detail: failed.length ? FAILED[failed[0]!.id] ?? "" : "all checks pass" },
    { title: "Robot", value: s.robot.speed_mps > 0 ? `${s.robot.speed_mps.toFixed(2)} m/s` : "still",
      tone: s.robot.speed_mps > 0 ? "ok" : "idle", detail: `${metres(s.robot.offset_m)} back` },
  ];
}
