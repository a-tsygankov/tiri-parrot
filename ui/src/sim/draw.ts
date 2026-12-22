// The two pictures: the top view of robot and cat, and the last-minute chart.
import type { SimState } from "./types.js";

export const STATE_COLOURS: Record<string, string> = {
  invite: "#c58bff", observe: "#7fa6ff", retreat: "#3ccf7a", pause: "#9fd8b8", freeze: "#7ad7f0",
  caught: "#f2b134", cooldown: "#a6adbd", ended: "#a6adbd", fault: "#ff6b6d",
};

const n = (v: number): string => v.toFixed(3);

function half(radius: number, colour: string, label: string, y: number): string {
  return `<path d="M${n(-radius)} ${n(y)}A${n(radius)} ${n(radius)} 0 0 1 ${n(radius)} ${n(y)}" fill="${colour}" fill-opacity=".09"
    stroke="${colour}" stroke-opacity=".7" stroke-width=".012"/><text transform="translate(0 ${n(y)}) rotate(42) translate(0 ${n(0.17 - radius)})" text-anchor="middle">${label}</text>`;
}

const CAT = `<g fill="#f0a35e"><ellipse cx="0" cy="-.13" rx=".1" ry=".17"/><circle cx="0" cy=".08" r=".09"/>
  <path d="M-.085 .09L-.075 .2L-.02 .15ZM.085 .09L.075 .2L.02 .15Z"/><path d="M0-.28q.12-.12 .02-.24" fill="none" stroke="#f0a35e" stroke-width=".035" stroke-linecap="round"/>
  <circle cx="-.035" cy=".1" r=".014" fill="#12141a"/><circle cx=".035" cy=".1" r=".014" fill="#12141a"/></g>`;

const ROBOT = `<g><rect x="-.15" y="-.09" width=".06" height=".18" rx=".025" fill="#8d95a8"/><rect x=".09" y="-.09" width=".06" height=".18" rx=".025" fill="#8d95a8"/>
  <rect x="-.09" y="-.065" width=".18" height=".13" rx=".03" fill="#e8eaf0"/><circle cx="-.035" cy="-.035" r=".018" fill="#12141a"/><circle cx=".035" cy="-.035" r=".018" fill="#12141a"/></g>`;

/** What the top view needs, live or from a recording. */
export interface SceneInput {
  config: Pick<SimState["config"], "invite_distance_m" | "retreat_trigger_m" | "freeze_distance_m" | "approach_mps">;
  limits: Pick<SimState["limits"], "catch_envelope_m">;
  robot: { offset_m: number };
  settings: { room_m: number };
  play: { decision: { state: string } | null };
  cat_status: string;
  observation: { distance_m: number | null; closing_speed_mps: number | null; bearing_deg: number | null } | null;
}

/** Metres, robot start at y = 0, camera looking up the picture, retreat going down. */
export function scene(s: SceneInput): string {
  const c = s.config, y = s.robot.offset_m, room = s.settings.room_m;
  const state = s.play.decision?.state;
  const colour = (state && STATE_COLOURS[state]) || "#7fa6ff";
  const parts = [
    `<line x1="-2.6" x2="2.6" y1="${n(room + 0.12)}" y2="${n(room + 0.12)}" stroke="#6b7285" stroke-width=".04"/>`,
    `<text x="-2.5" y="${n(room + 0.06)}">wall</text>`,
    `<line x1="0" x2="0" y1="0" y2="${n(y)}" stroke="${colour}" stroke-width=".03" stroke-dasharray=".05 .05"/>`,
    half(c.invite_distance_m, "#c58bff", `far ${c.invite_distance_m} m`, y),
    half(c.retreat_trigger_m, "#3ccf7a", `runs ${c.retreat_trigger_m} m`, y),
    half(c.freeze_distance_m, "#7ad7f0", `freezes ${c.freeze_distance_m} m`, y),
    half(s.limits.catch_envelope_m, "#f2b134", `caught ${s.limits.catch_envelope_m} m`, y),
    `<circle cx="0" cy="${n(y)}" r=".32" fill="${colour}" fill-opacity="${state ? ".35" : "0"}"/>`,
    `<g transform="translate(0 ${n(y)}) scale(1.5)">${ROBOT}</g>`,
  ];
  const o = s.observation;
  const likely = s.cat_status === "likely"; // drawn fainter
  if ((s.cat_status === "present" || likely) && o?.distance_m != null) {
    const angle = (o.bearing_deg ?? 0) * Math.PI / 180, d = Math.min(o.distance_m, 3.5 + y);
    const x = Math.sin(angle) * d, cy = y - Math.cos(angle) * d;
    const v = o.closing_speed_mps ?? 0;
    parts.push(`<line x1="0" y1="${n(y)}" x2="${n(x)}" y2="${n(cy)}" stroke="#fff" stroke-opacity=".35" stroke-width=".012"/>`);
    if (Math.abs(v) >= c.approach_mps) {
      const k = 1 - Math.sign(v) * (0.25 + Math.min(1, Math.abs(v)) * 0.6) / d; // longer when faster
      parts.push(`<line x1="${n(x)}" y1="${n(cy)}" x2="${n(x * k)}" y2="${n(y + (cy - y) * k)}" stroke="#f0a35e" stroke-width=".04"/>`);
    }
    parts.push(`<g transform="translate(${n(x)} ${n(cy)}) scale(1.4)"${likely ? ` opacity=".5"` : ""}>${CAT}</g>`,
      `<text x="${n(x + 0.24)}" y="${n(cy)}" style="fill:#fff;font-size:.2px;font-weight:700">${likely ? "likely " : ""}${o.distance_m.toFixed(2)} m</text>`);
  }
  return parts.join("");
}

export interface Sample { t: number; distance: number | null; state: string | null }
export const WINDOW_S = 60;

/** Cat distance over a strip coloured by robot state. Coordinates are pixels of a 400 x 150 box. */
export function timeline(samples: Sample[], sounds: number[], now: number, s: SimState): string {
  const width = 400, left = 30, top = 8, bottom = 112, far = 4;
  const x = (t: number): number => width - (now - t) / WINDOW_S * (width - left);
  const y = (d: number): number => bottom - Math.min(d, far) / far * (bottom - top);
  const parts: string[] = [];
  for (const [d, colour] of [[s.config.retreat_trigger_m, "#3ccf7a"], [s.config.freeze_distance_m, "#7ad7f0"],
    [s.limits.catch_envelope_m, "#f2b134"]] as const) {
    parts.push(`<line x1="${left}" x2="${width}" y1="${n(y(d))}" y2="${n(y(d))}" stroke="${colour}" stroke-opacity=".5" stroke-dasharray="3 4"/>
      <text x="2" y="${n(y(d) + 4)}">${d} m</text>`);
  }
  let line = "", open = false;
  let state: string | null = null, from = 0;
  const close = (t: number): void => {
    if (state !== null) parts.push(`<rect x="${n(x(from))}" width="${n(Math.max(0.5, x(t) - x(from)))}" y="120" height="14" fill="${STATE_COLOURS[state] ?? "#666"}"/>`);
  };
  for (const p of samples) {
    if (p.distance === null) open = false;
    else {
      line += `${open ? "L" : "M"}${n(x(p.t))} ${n(y(p.distance))}`;
      open = true;
    }
    if (state !== p.state) {
      close(p.t);
      state = p.state;
      from = p.t;
    }
  }
  close(now);
  parts.push(`<path d="${line}" fill="none" stroke="#f0a35e" stroke-width="2"/>`);
  for (const t of sounds) parts.push(`<line x1="${n(x(t))}" x2="${n(x(t))}" y1="138" y2="148" stroke="#fff" stroke-width="2"/>`);
  parts.push(`<text x="2" y="131">state</text><text x="2" y="147">sound</text>`);
  return parts.join("");
}
