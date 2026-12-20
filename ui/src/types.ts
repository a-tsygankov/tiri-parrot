// Wire types for the control app API, schema 1. Source of truth: docs/CONTROL-APP.md.

export type SafetyState = "idle" | "armed" | "latched";

/** Known behavior states; any other string from the server is shown verbatim. */
export type BehaviorState =
  | "idle" | "preflight" | "invite" | "observe" | "retreat" | "pause"
  | "freeze" | "caught" | "cooldown" | "ended" | "fault";

/** Game mode name from GET /api/v1/modes (play_modes.MODES); "prey" is the server's alias for the default. */
export type Mode = string;

export interface GameModeInfo {
  name: string;
  summary: string;
  scenario_ids: string[];
  default: boolean;
}

export interface ModesResponse {
  default: string;
  modes: GameModeInfo[];
}

export type FaultKind = "link-loss" | "stale-camera" | "cat-near" | "cat-hidden" | "blocked-path" | "low-battery";

export const FAULT_KINDS: readonly FaultKind[] = [
  "link-loss", "stale-camera", "cat-near", "cat-hidden", "blocked-path", "low-battery",
];

export interface Speed {
  speed_mps: number;
  reason: string;
}

export interface Interlocks {
  owner: boolean;
  link: boolean;
  battery: boolean;
  fresh_observation: boolean;
  path_clear: boolean;
}

export interface VideoInfo {
  available: boolean;
  url: string | null;
  format?: "mjpeg" | null;
  source?: string | null;
}

export interface BenchStatus {
  command_percent: number;
  motor_percent: number | null;
  posture: string | null;
  alert: string | null;
  event_kinds: number;
  gate_reason: string | null;
}

export interface Status {
  schema: 1;
  server_time: number;
  monotonic: number;
  source: "simulator" | "robot-bench" | string;
  robot: {
    connected: boolean;
    battery_pct: number | null;
    battery_ok: boolean;
    commanded_speed_mps: number;
    measured_speed_mps: number | null;
    /** Bench mode only (source "robot-bench"); absent from older servers. */
    bench?: BenchStatus | null;
  };
  safety: {
    state: SafetyState;
    latched: boolean;
    reason: string | null;
    owner_held: boolean;
    interlocks: Interlocks;
  };
  behavior: {
    mode: Mode | null;
    state: BehaviorState | string;
    intent_reason: string | null;
    proposed: Speed | null;
    allowed: Speed | null;
    can_rearm: boolean;
    rearm_pending_s: number | null;
  };
  perception: {
    cat_status: "present" | "absent" | "unknown" | string;
    cat_distance_m: number | null;
    closing_speed_mps: number | null;
    source: string;
    observation_age_s: number | null;
    retreat_clear: boolean;
  };
  session: {
    id: string | null;
    seed: number | null;
    arm_refusal: string | null;
    elapsed_s: number | null;
    limit_s: number;
    preflight_deadline_s: number | null;
  };
  video: VideoInfo;
  sound: {
    muted: boolean;
    backend: "browser" | "aplay" | "none" | string;
    last_cue: { action: string; clip: string | null; state: string; reason: string } | null;
  };
  faults: string[];
}

export interface AppEvent {
  schema: 1;
  seq: number;
  t: number;
  mono: number;
  session: string | null;
  kind: string;
  detail: Record<string, unknown>;
}

export interface Detection {
  type: "detection";
  t: number;
  frame_t: number;
  objects: { label: string; confidence: number; bbox: [number, number, number, number]; distance_m: number | null }[];
}

export type ServerMessage =
  | { type: "status"; status: Status }
  | { type: "event"; event: AppEvent }
  | { type: "hello-ack"; authenticated: boolean }
  | Detection;

export type ClientMessage =
  | { type: "hello"; token: string }
  | { type: "deadman"; held: boolean }
  | { type: "stop" };

export interface ApiErrorBody {
  error: string;
  detail: string;
}

/** GET /api/v1/sessions item (session_log.summarize). */
export interface SessionSummary {
  id: string;
  started_at: number | null;
  ended_at: number | null;
  end_reason: string | null;
  stops: (string | null)[];
  events: number;
  seed: number | null;
  source: string | null;
  mode?: string | null;
}

export interface SessionsResponse {
  enabled: boolean;
  sessions: SessionSummary[];
}
