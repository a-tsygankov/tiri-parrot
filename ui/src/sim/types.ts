// State sent by tiri_parrot/live_sim.py (LiveSim.state), ten times a second.

export interface Settings {
  source: "browser" | "phone";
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

// Recordings, sent by /api/recordings (sim_recordings.Library.listing)
export interface Mark { t: number; reason: string; by: "hand" | "simulator"; cat?: boolean; context?: boolean }
export interface Clip { id: string; start_s: number; duration_s: number; keep: boolean; marks: Mark[]; expires_at: number | null }
export interface Recording { id: string; created: number; bytes: number; duration_s: number; clips: Clip[] }
export interface Listing {
  limits: { plain_days: number; marked_days: number; max_gb: number };
  used_bytes: number;
  recordings: Recording[];
}

/** One column of a comparison (sim_replay.metrics). */
export interface Metrics {
  pictures: number; results_per_s: number | null; detect_ms: number | null;
  found_share: number | null; confidence: number | null; known_share: number | null; lost: number;
  labels: number; labels_right: number;
  played: boolean; runs: number; caught: number; stops: Record<string, number>;
}
export interface CompareReport {
  id: string; seconds: number; same: boolean; holes: number; parrot_off: boolean;
  changed: Record<string, [unknown, unknown]>;
  columns: { original: Metrics; first: Metrics; second: Metrics };
  differences: { t: number; seconds: number; found_by: "first" | "second" }[];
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
  cat_status: "present" | "absent" | "unknown";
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
  recording: { id: string; seconds: number; bytes: number; pictures: number; dropped: number } | null;
  record_problem: string | null;
  replay: { id: string; t: number; end_s: number; repeat: boolean } | null;
  replay_problem: string | null;
  compare: { id: string; running: boolean; progress: number; error: string | null; result: CompareReport | null } | null;
  recordings_revision: number;
  events: { n: number; t: number; kind: string; text: string }[];
  cue: { n: number; action: string; clip: string | null; gain: number };
}
