// State sent by tiri_parrot/live_sim.py (LiveSim.state), ten times a second.

export interface Settings {
  source: "browser" | "phone" | "robot";
  view: "front-camera" | "room-camera";
  mode: string;
  detector: string;
  fov_deg: number;
  cat_height_m: number;
  max_age_s: number;
  room_m: number;
  auto_restart: boolean;
  sound: boolean;
  link: boolean;
  owner: boolean;
  battery: boolean;
  path: boolean;
  parrot: boolean;
  parrot_fov_deg: number;
  parrot_blur_px: number;
  parrot_poor_light: number;
  parrot_jpeg_quality: number;
  parrot_fps: number;
  parrot_delay_ms: number;
  parrot_loss: number;
}

/** The real robot's camera (robot_camera.RobotCamera.state). "lost" tries again by itself. */
export interface RobotCamera {
  state: "off" | "connecting" | "waiting" | "live" | "lost";
  problem: string | null; battery: number | null; address: string;
  pictures: number; incomplete: number; // since it connected; incomplete ones were lost on the way
}

/** The same pictures seen by both cameras. Confidences are sums over the pictures. */
export interface Comparison {
  seq: number;
  boxes: { box: [number, number, number, number]; confidence: number }[];
  pictures: number;
  clean_found: number;
  parrot_found: number;
  clean_confidence: number;
  parrot_confidence: number;
}

/** How the rules judged the newest picture (recognition.Verdict). */
export interface Verdict { limit: number; confidence: number; accepted: string | null; blocked: string | null; waits?: string | null;
  // since 0.17.0, only when rules are on: what they changed and why
  before?: string | null; after?: string | null; votes?: [string, number, number | "wait"][];
  facts?: { light: number | null; since_clear: number | null; clear: number | null } }
/** One pluggable rule and its numbers, described by the simulator (plugins.Registry.describe). */
export interface RulePart {
  id: string; switch: string; title: string; detail: string;
  numbers: { name: string; label: string; low: number; high: number; step: number }[];
}
/** Answer of /api/rules. The settings are flat: rule_<id> and rule_<id>_<number>. */
export interface RuleSets {
  parts: RulePart[]; presets: Record<string, Record<string, number | boolean>>; saved: Record<string, Record<string, number | boolean>>;
}

// Recordings, sent by /api/recordings (sim_recordings.Library.listing)
export interface Mark { t: number; reason: string; by: "hand" | "simulator"; cat?: boolean; context?: boolean }
/** Counts over one clip or several (sim_recordings.summarize). */
export interface Counts {
  analysed: number; sure?: number | null; likely?: number | null; // counted since 0.15.0
  confirmed?: number | null; unconfirmed?: number | null; // since 0.16.0: what the next picture said about new finds
  found: number; confidence_sum: number; lost: number;
  runs: number; caught: number; stops: number; played: boolean; ms: number | null;
}
export interface ClipSummary extends Counts { best: { i: number; confidence: number; area: number } | null }
export interface Clip {
  id: string; start_s: number; duration_s: number; keep: boolean; marks: Mark[]; expires_at: number | null;
  frames: number; summary: ClipSummary;
}
/** What one model found: "live" while recording, others from later reruns. */
export interface Run {
  id: string; model: string; created: number;
  every: boolean; // analysed every picture; otherwise it skipped pictures while busy, as live
  current: boolean; // used the page's settings instead of the recorded ones
  changed: Record<string, [unknown, unknown]>;
  rules?: string | null; // name of the recognition rules
  reused?: string; // the run whose finds were judged again, without a model
  blind?: boolean; // those finds came without brightness and other things in the picture
  parrot: boolean; detect_ms: number | null; clips: number; summary: Counts;
}
export interface Recording {
  id: string; created: number; bytes: number; duration_s: number; clips: Clip[];
  auto: boolean; source: string; frames: number; runs: Run[];
}
export interface Limits { auto_days: number; plain_days: number; marked_days: number; max_gb: number; auto_record: boolean }
export interface Listing { limits: Limits; used_bytes: number; recordings: Recording[] }

// One recording in full, sent by /api/recordings/detail (sim_replay.Studio.detail). Times run from its start.
export interface ResultLine {
  kind: "result"; t: number; picture_t: number; ms: number; found: boolean; best: number;
  boxes: number[][]; // x, y, width, height as shares of the picture, confidence (missing before 0.13.0)
  target?: number[] | null; status: string; confidence: number;
  distance_m: number | null; closing_speed_mps: number | null; tracks: number;
  verdict?: Verdict | null; light?: number | null; others?: (string | number)[][]; // since 0.15.0
  bearing_deg?: number | null; offset_m?: number; // how far the robot had run, missing before 0.13.0
}
export interface DecisionLine { kind: "decision"; t: number; state: string; stop_cause: string | null; reason: string; again?: boolean } // again: repeated at the start of a part
export interface LogLine { kind: "log"; t: number; event: string; text: string }
export interface ErrorLine { kind: "error"; t: number; text: string }
export type TraceLine = ResultLine | DecisionLine | LogLine | ErrorLine;
/** Distances of the game that was played, for the top view. */
export interface SceneSettings { config: SimState["config"]; room_m: number; catch_envelope_m: number }
export interface Detail {
  id: string; created: number; size: [number, number] | null; auto: boolean; source: string;
  clips: { id: string; start_s: number; duration_s: number; keep: boolean; marks: Mark[]; expires_at: number | null; times: number[] }[];
  runs: (Run & { lines: TraceLine[]; scene: SceneSettings; why: RunWhy | null; min_confidence: number })[];
}

// Why a cat was missed (sim_why.py).
export type Cause = "parrot" | "dark" | "small" | "edge" | "brighter" | "sharper" | "turned" | "closer" | "confused" | "close-call" | "unclear";
export interface ModelWhy {
  model: string; problem?: string; confidence: number; box: number[] | null; cause: Cause | null; // null: it found the cat
  others: { label: string; confidence: number; box: number[]; instead: boolean }[];
  tries: { name: string; confidence: number; box: number[] | null }[];
}
/** One picture, answered by /api/why. */
export interface PictureWhy { parrot: boolean; brightness: number; cat: { box: number[]; by: string } | null; models: ModelWhy[] }
/** All misses of one run. */
export interface RunWhy {
  not_found: number; looked: number; missed: number; explained: number;
  causes: { cause: Cause; count: number; times: number[]; instead: string[] }[];
}

export interface Intent { speed_mps: number; reason: string }

export interface Decision {
  t: number;
  state: string;
  proposed: Intent;
  allowed: Intent;
  latched: boolean;
  stop_cause: string | null;
}

export interface SimState {
  t: number;
  settings: Settings;
  frame: { seq: number; width: number; height: number } | null;
  rates: {
    camera_fps: number;
    detector_fps: number;
    detect_ms: number | null;
    age_p95_s: number | null;
    too_old_share: number | null;
  };
  comparison: Comparison;
  presets: Record<string, Record<string, number>>;
  detectors: { name: string; problem: string | null }[];
  detector_error: string | null;
  detections: { box: [number, number, number, number]; confidence: number; distance_m: number }[];
  tracks: {
    id: number; hits: number; confidence: number; distance_m: number; closing_speed_mps: number;
    box: [number, number, number, number]; coasting: boolean;
  }[];
  target_id: number | null;
  camera_distance_m: number | null;
  observation: {
    detected: boolean | null; distance_m: number | null; closing_speed_mps: number | null;
    bearing_deg: number | null; confidence: number; age_s: number;
  } | null;
  cat_status: "present" | "likely" | "absent" | "unknown";
  verdict: Verdict | null;
  play: { on: boolean; session: number | null; refusal: string | null; decision: Decision | null; session_s: number };
  robot: { offset_m: number; speed_mps: number };
  interlocks: { connected: boolean; owner_held: boolean; battery_ok: boolean; retreat_clear: boolean };
  config: {
    freeze_distance_m: number; freeze_release_m: number; retreat_trigger_m: number; invite_distance_m: number;
    approach_mps: number; pounce_freeze_mps: number | null; disengage_s: number;
  };
  limits: {
    catch_envelope_m: number; min_confidence: number; max_age_s: number; robot_max_age_s: number;
    release_distance_m: number;
  };
  recording: { id: string; seconds: number; bytes: number; pictures: number; dropped: number; auto: boolean; keeping: boolean } | null;
  record_problem: string | null;
  replay: { id: string; t: number; end_s: number; repeat: boolean } | null;
  replay_problem: string | null;
  rerun: { n: number; id: string; model: string; running: boolean; progress: number; error: string | null; run: string | null; why: boolean; reuse?: boolean } | null;
  versions: { server: string; ui: string; phone: string | null };
  recordings_revision: number;
  robot_camera: RobotCamera;
  events: { n: number; t: number; kind: string; text: string }[];
  cue: { n: number; action: string; clip: string | null; gain: number };
}
