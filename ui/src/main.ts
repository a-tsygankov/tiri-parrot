// Control app entry point: wires the DOM to the control server.
import { ApiError, ControlClient, type LinkState } from "./api.js";
import { Deadman } from "./deadman.js";
import {
  batteryLevel, benchViews, describeIntent, modeLabel, sessionRows, canArm, describeSource, hasSimFaults, canEnd, describeCat, describeSoundBackend, isAllowedSoundUrl, describeEvent, describeReason, describeRefusal, describeState, fmtDuration, fmtNumber,
  interlockViews, isStale, takeTokenFromHash, wsUrl,
} from "./format.js";
import { UI_BUILD, UI_VERSION } from "./build-info.js";
import { buzz, isStandalone, parseTokenInput, WakeLockKeeper, wantsWakeLock, type WakeLockLike } from "./phone.js";
import { releaseLabel, UpdateManager, type Notice } from "./update.js";
import { FAULT_KINDS, type ModesResponse, type SessionsResponse, type AppEvent, type Detection, type FaultKind, type ServerMessage, type Status } from "./types.js";

const TOKEN_KEY = "tiri-control-token";
const MAX_EVENTS = 50;

function $(id: string): HTMLElement {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el;
}

function setText(id: string, text: string): void {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
}

// --- token: from the URL fragment once, then session storage. An installed app
// starts without the fragment, so the owner can paste the token once and choose
// to remember it on this device (local storage).
const standalone = isStandalone({ matchMedia: (q) => window.matchMedia(q), navigator: navigator as { standalone?: boolean } });
document.body.classList.toggle("standalone", standalone);
const fromHash = takeTokenFromHash(location.hash);
if (fromHash.token) {
  sessionStorage.setItem(TOKEN_KEY, fromHash.token);
  history.replaceState(null, "", location.pathname + location.search + fromHash.rest);
}
let token = sessionStorage.getItem(TOKEN_KEY) ?? localStorage.getItem(TOKEN_KEY);

function forgetToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(TOKEN_KEY);
  token = null;
  client.setToken(null);
  authenticated = false;
  deadman.release();
}

let status: Status | null = null;
let statusAt: number | null = null;
let authenticated = false;
let link: LinkState = "connecting";
const events: AppEvent[] = [];
let lastSeq = 0;
let live = false; // events from the initial history load are not played

const client = new ControlClient(wsUrl(location), { onMessage, onLink }, token);
const deadman = new Deadman(
  (held) => client.sendWs({ type: "deadman", held }),
  { setInterval: (fn, ms) => window.setInterval(fn, ms), clearInterval: (h) => window.clearInterval(h as number) },
  (held) => {
    buzz(navigator, held ? 15 : [30, 40, 30]);
    const btn = $("deadman");
    btn.setAttribute("aria-pressed", String(held));
    btn.textContent = held ? "Holding — release to stop" : "Hold to play";
  },
);

function onLink(state: LinkState): void {
  const reconnected = state === "live" && link !== "live";
  link = state;
  if (reconnected) {
    updates.check();
    void loadServerVersion();
    scheduleSessions();
  }
  if (state !== "live") {
    authenticated = false;
    deadman.release();
  }
  render();
}

function onMessage(msg: ServerMessage): void {
  switch (msg.type) {
    case "status":
      status = msg.status;
      statusAt = performance.now();
      break;
    case "event":
      pushEvent(msg.event);
      break;
    case "hello-ack":
      authenticated = msg.authenticated;
      if (!authenticated) {
        forgetToken();
        showBanner("The token was not accepted, so this device forgot it. Paste the link the server printed.", true);
      }
      break;
    case "detection":
      drawDetections(msg);
      return;
  }
  render();
}

// --- sound on this device (browser backend): opt-in per tab, never above the cue gain
let localAudio: HTMLAudioElement | null = null;
function handleSoundEvent(e: AppEvent): void {
  if (e.kind !== "sound" || !($("local-sound") as HTMLInputElement).checked) return;
  const d = e.detail;
  if (d["action"] === "stop") {
    localAudio?.pause();
    return;
  }
  const url = d["url"];
  const gain = Number(d["gain"]);
  if (d["action"] !== "play" || !isAllowedSoundUrl(url) || !(gain >= 0 && gain <= 1)) return;
  localAudio?.pause();
  localAudio = new Audio(url);
  localAudio.volume = gain;
  void localAudio.play().catch(() => showBanner("This browser blocked sound. Tap the page, then try again."));
}

// --- past sessions (server keeps them only with --log-dir)
let sessionsTimer: number | null = null;
function scheduleSessions(): void {
  if (sessionsTimer !== null) return;
  sessionsTimer = window.setTimeout(() => { sessionsTimer = null; void loadSessions();
void loadModes(); }, 500);
}
async function loadSessions(): Promise<void> {
  let data: SessionsResponse;
  try {
    const res = await fetch("/api/v1/sessions", { cache: "no-store", credentials: "same-origin" });
    if (!res.ok) return;
    data = (await res.json()) as SessionsResponse;
  } catch {
    return; // offline: keep what is shown
  }
  const list = $("sessions");
  const rows = sessionRows(data.sessions ?? []).slice(0, 10);
  setText("sessions-hint", !data.enabled ? "The server is not keeping session logs (start it with --log-dir)."
    : rows.length === 0 ? "No sessions recorded yet." : "Newest first. Download a log to review a session.");
  list.replaceChildren(...rows.map((r) => {
    const li = document.createElement("li");
    const when = document.createElement("span");
    when.className = "when";
    when.textContent = `${r.when} · ${r.length}`;
    const outcome = document.createElement("span");
    outcome.className = "outcome";
    outcome.textContent = r.outcome;
    const a = document.createElement("a");
    a.href = r.href;
    a.textContent = "Download";
    a.setAttribute("download", `tiri-${r.id}.jsonl`);
    a.setAttribute("aria-label", `Download log of the session at ${r.when}`);
    li.append(when, outcome, a);
    return li;
  }));
}

function pushEvent(e: AppEvent): void {
  if (e.seq <= lastSeq) return;
  lastSeq = e.seq;
  if (live) handleSoundEvent(e);
  if (live && (e.kind === "session-end" || e.kind === "stop" || e.kind === "session-start")) scheduleSessions();
  events.unshift(e);
  events.length = Math.min(events.length, MAX_EVENTS);
}

// --- STOP: always enabled, both channels, keyboard shortcut
async function stopNow(): Promise<void> {
  deadman.release();
  const btn = $("stop");
  btn.classList.add("sent");
  const ok = await client.stop();
  if (!ok) showBanner("STOP could not reach the server. Switch the robot off.", true);
  setTimeout(() => btn.classList.remove("sent"), 400);
}
$("stop").addEventListener("click", () => void stopNow());
document.addEventListener("keydown", (ev) => {
  if (ev.code === "Space" || ev.code === "Escape") {
    const target = ev.target as HTMLElement | null;
    if (target && (target.tagName === "SELECT" || target.tagName === "INPUT")) return;
    ev.preventDefault();
    void stopNow();
  }
});

// --- deadman: pointer held = held; anything else = release
const dm = $("deadman");
dm.addEventListener("pointerdown", (ev) => {
  if (!authenticated || link !== "live") return;
  dm.setPointerCapture(ev.pointerId);
  deadman.press();
});
for (const type of ["pointerup", "pointercancel", "lostpointercapture"] as const) {
  dm.addEventListener(type, () => deadman.release());
}
dm.addEventListener("contextmenu", (ev) => ev.preventDefault());
// Anything that takes the page away from the owner's thumb lets go: switching
// app, locking the phone, the tab being frozen or unloaded, the window losing focus.
window.addEventListener("blur", () => deadman.release());
window.addEventListener("pagehide", () => deadman.release());
document.addEventListener("freeze", () => deadman.release());
document.addEventListener("visibilitychange", () => {
  if (document.hidden) deadman.release();
  else render(); // re-request the wake lock the browser dropped
});

// --- screen wake lock while the robot may move (a sleeping screen would stop it)
const wakeLock = new WakeLockKeeper((navigator as { wakeLock?: WakeLockLike }).wakeLock);

// --- session controls
async function command(fn: () => Promise<Status>): Promise<void> {
  try {
    status = await fn();
    statusAt = performance.now();
    hideBanner();
  } catch (err) {
    showBanner(err instanceof ApiError ? err.message : "Request failed", true);
  }
  render();
}
// --- game mode picker (GET /api/v1/modes); the choice is remembered on this device
const MODE_KEY = "tiri-control-mode";
const modeSelect = $("mode-select") as HTMLSelectElement;
let modeSummaries: Record<string, string> = {};
function showModeSummary(): void {
  const name = modeSelect.value;
  if (modeSummaries[name]) setText("mode-summary", modeSummaries[name]);
}
async function loadModes(): Promise<void> {
  try {
    const res = await fetch("/api/v1/modes", { cache: "no-store", credentials: "same-origin" });
    if (!res.ok) return; // older server: only the default mode
    const data = (await res.json()) as ModesResponse;
    modeSummaries = Object.fromEntries(data.modes.map((m) => [m.name, m.summary]));
    modeSelect.replaceChildren(...data.modes.map((m) => {
      const o = document.createElement("option");
      o.value = m.name;
      o.textContent = m.default ? `${modeLabel(m.name)} (default)` : modeLabel(m.name);
      return o;
    }));
    const saved = localStorage.getItem(MODE_KEY);
    modeSelect.value = saved && saved in modeSummaries ? saved : data.default;
    showModeSummary();
  } catch {
    // offline: keep the default option
  }
}
modeSelect.addEventListener("change", () => {
  if (modeSelect.value) localStorage.setItem(MODE_KEY, modeSelect.value);
  showModeSummary();
});
$("arm").addEventListener("click", () => void command(() => client.arm(modeSelect.value || undefined)));
$("end").addEventListener("click", () => { deadman.release(); void command(() => client.end()); });
$("rearm").addEventListener("click", () => void command(() => client.rearm()));
$("sound-toggle").addEventListener("click", () => void command(() => client.setSound(!(status?.sound.muted ?? true))));
$("local-sound").addEventListener("change", (ev) => {
  if (!(ev.target as HTMLInputElement).checked) localAudio?.pause();
});

// --- unlock: paste the token (installed app) and optionally remember it
($("remember") as HTMLInputElement).checked = standalone;
$("unlock").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const input = $("token-input") as HTMLInputElement;
  const value = parseTokenInput(input.value);
  if (!value) {
    showBanner("That is not a token. Paste the link the server printed, or the part after #token=.", true);
    return;
  }
  input.value = "";
  token = value;
  sessionStorage.setItem(TOKEN_KEY, value);
  if (($("remember") as HTMLInputElement).checked) localStorage.setItem(TOKEN_KEY, value);
  client.setToken(value);
  hideBanner();
  render();
});
$("forget").addEventListener("click", () => { forgetToken(); render(); });

// --- simulator faults
const faultBox = $("faults");
for (const kind of FAULT_KINDS) {
  const label = document.createElement("label");
  const input = document.createElement("input");
  input.type = "checkbox";
  input.dataset["kind"] = kind;
  input.addEventListener("change", () => void command(() => client.setFault(kind as FaultKind, input.checked)));
  label.append(input, document.createTextNode(kind));
  faultBox.append(label);
}

// --- banner
function showBanner(text: string, error = false): void {
  const b = $("banner");
  b.textContent = text;
  b.classList.toggle("error", error);
  b.hidden = false;
}
function hideBanner(): void {
  $("banner").hidden = true;
}

// --- video (placeholder until a source exists)
function renderVideo(s: Status): void {
  const img = $("video-img") as HTMLImageElement;
  const empty = $("video-empty");
  if (s.video.available && s.video.url) {
    if (img.getAttribute("src") !== s.video.url) img.src = s.video.url;
    img.hidden = false;
    empty.hidden = true;
    setText("video-source", s.video.source === "synthetic-demo" ? "synthetic demo clip, display only" : (s.video.source ?? ""));
  } else {
    img.hidden = true;
    img.removeAttribute("src");
    empty.hidden = false;
    $("video-overlay").replaceChildren();
    setText("video-source", "");
  }
}

function drawDetections(d: Detection): void {
  const svg = $("video-overlay");
  const ns = "http://www.w3.org/2000/svg";
  svg.replaceChildren(...d.objects.map((o) => {
    const r = document.createElementNS(ns, "rect");
    const [x, y, w, h] = o.bbox;
    r.setAttribute("x", String(x));
    r.setAttribute("y", String(y));
    r.setAttribute("width", String(w));
    r.setAttribute("height", String(h));
    const title = document.createElementNS(ns, "title");
    title.textContent = `${o.label} ${(o.confidence * 100).toFixed(0)}%`;
    r.append(title);
    return r;
  }));
}

// --- render
function render(): void {
  updates.refresh(); // Reload is held back while the robot may move
  const now = performance.now();
  const stale = isStale(statusAt, now);
  document.body.classList.toggle("stale", stale);
  const linkEl = $("link");
  linkEl.dataset["state"] = link;
  setText("link-text", link === "live" ? (stale ? "status stale" : "live") : link === "connecting" ? "connecting…" : "offline, retrying");
  setText("age", statusAt === null ? "" : `${Math.round(now - statusAt)} ms`);
  $("offline").hidden = link !== "offline";
  $("unlock").hidden = token !== null;
  $("forget").hidden = token === null || localStorage.getItem(TOKEN_KEY) === null;
  wakeLock.want(link === "live" && !document.hidden && wantsWakeLock(status));

  const s = status;
  ($("arm") as HTMLButtonElement).disabled = !canArm(s, authenticated && link === "live");
  ($("end") as HTMLButtonElement).disabled = !s || !token || !canEnd(s);
  ($("deadman") as HTMLButtonElement).disabled = !authenticated || link !== "live";
  setText("deadman-hint", !token
    ? "Read-only: open the link with the token that the server printed to arm a session."
    : s?.session.arm_refusal
      ? describeRefusal(s.session.arm_refusal)
      : s?.behavior.rearm_pending_s != null
        ? `Rearm requested: hold to play once the cat has moved away (${s.behavior.rearm_pending_s.toFixed(0)} s left).`
      : "Press and hold while the robot may move. Letting go stops it.");
  if (!s) return;

  setText("source", describeSource(s.source));
  $("source").classList.toggle("live-robot", s.source !== "simulator");

  const safety = $("safety-card");
  safety.dataset["state"] = s.safety.state;
  setText("safety-state", s.safety.state === "latched" ? "STOPPED (latched)" : s.safety.state === "armed" ? "ARMED" : "IDLE");
  setText("safety-reason", describeReason(s.safety.reason));
  const pills = $("interlocks");
  pills.replaceChildren(...interlockViews(s.safety.interlocks).map((v) => {
    const li = document.createElement("li");
    li.className = `pill ${v.ok ? "ok" : "bad"}`;
    li.textContent = `${v.ok ? "✓" : "✗"} ${v.label}`;
    return li;
  }));
  setText("cat-distance", describeCat(s.perception.cat_status, s.perception.cat_distance_m, s.perception.closing_speed_mps));

  setText("behavior-state", describeState(String(s.behavior.state)));
  setText("behavior-mode", modeLabel(s.behavior.mode));
  modeSelect.disabled = s.safety.state === "armed"; // the mode is fixed for a running session
  setText("proposed", s.behavior.proposed ? `${s.behavior.proposed.speed_mps.toFixed(2)} m/s (${describeIntent(s.behavior.proposed.reason)})` : "—");
  setText("allowed", s.behavior.allowed ? `${s.behavior.allowed.speed_mps.toFixed(2)} m/s` : "—");
  setText("obs-age", s.perception.observation_age_s === null ? "—" : `${Math.round(s.perception.observation_age_s * 1000)} ms`);
  ($("rearm") as HTMLButtonElement).hidden = !s.behavior.can_rearm;

  const pre = s.session.preflight_deadline_s;
  setText("elapsed", pre !== null ? `hold within ${pre.toFixed(0)} s` : fmtDuration(s.session.elapsed_s));
  setText("limit", fmtDuration(s.session.limit_s));
  setText("session-id", s.session.id ?? "—");
  setText("session-seed", s.session.seed === null ? "—" : String(s.session.seed));

  const level = batteryLevel(s.robot.battery_pct);
  $("battery").dataset["level"] = level;
  ($("battery-fill") as HTMLElement).style.width = `${Math.max(0, Math.min(100, s.robot.battery_pct ?? 0))}%`;
  setText("battery-text", s.robot.battery_pct === null ? "Battery unknown" : `${s.robot.battery_pct.toFixed(0)} %`);
  setText("robot-link", s.robot.connected ? "connected" : "lost");
  setText("cmd-speed", fmtNumber(s.robot.commanded_speed_mps, 2, "m/s"));
  setText("meas-speed", fmtNumber(s.robot.measured_speed_mps, 2, "m/s"));
  const bench = benchViews(s.robot.bench);
  $("bench-evidence").hidden = bench === null;
  if (bench) for (const [id, text] of Object.entries(bench)) setText(id, text);

  for (const input of faultBox.querySelectorAll<HTMLInputElement>("input")) {
    input.checked = s.faults.includes(input.dataset["kind"] ?? "");
    input.disabled = !token;
  }
  ($("faults-card") as HTMLElement).hidden = !hasSimFaults(s.source);

  renderVideo(s);

  setText("sound-state", s.sound.muted ? "Muted" : "On");
  setText("sound-backend", describeSoundBackend(s.sound.backend));
  setText("sound-toggle", s.sound.muted ? "Unmute sounds" : "Mute sounds");
  ($("sound-toggle") as HTMLButtonElement).disabled = !token;
  ($("local-sound-row") as HTMLElement).hidden = s.sound.backend !== "browser";
  const cue = s.sound.last_cue;
  setText("sound-last", cue ? (cue.action === "play" ? `${cue.clip} (${cue.state})` : `${cue.action} (${cue.reason})`) : "—");

  const list = $("events");
  if (list.dataset["seq"] !== String(lastSeq)) {
    list.dataset["seq"] = String(lastSeq);
    list.replaceChildren(...events.map((e) => {
      const li = document.createElement("li");
      if (e.kind === "stop") li.className = "ev-stop";
      const time = document.createElement("time");
      time.textContent = new Date(e.t * 1000).toLocaleTimeString();
      li.append(time, document.createTextNode(describeEvent(e)));
      return li;
    }));
  }
}

async function loadInitialEvents(): Promise<void> {
  try {
    const res = await fetch("/api/v1/events?limit=50", { cache: "no-store" });
    const data = (await res.json()) as { events: AppEvent[] };
    for (const e of data.events) pushEvent(e);
    render();
  } catch {
    // the WebSocket will deliver new events anyway
  }
}

// --- releases: visible versions and the update notice (see update.ts)
const updates = new UpdateManager({
  current: { ui: UI_VERSION, build: UI_BUILD },
  mayMove: () => wantsWakeLock(status),
  hasDraft: () => ($("token-input") as HTMLInputElement).value.trim() !== "",
  show: showUpdateNotice,
});
function showUpdateNotice(n: Notice | null): void {
  const box = $("update");
  box.hidden = n === null;
  if (!n) return;
  setText("update-text", n.text);
  const btn = $("update-reload") as HTMLButtonElement;
  btn.hidden = n.button === "none";
  btn.disabled = n.button === "blocked";
  btn.textContent = n.button === "blocked" ? "Reload after stop" : "Reload";
}
$("update-reload").addEventListener("click", () => updates.reload());
$("update-dismiss").addEventListener("click", () => updates.dismiss());
$("token-input").addEventListener("input", () => updates.refresh());
let serverVersion = "—";
async function loadServerVersion(): Promise<void> {
  try {
    const res = await fetch("/api/v1/version", { cache: "no-store", credentials: "same-origin" });
    if (res.ok) {
      const v = (await res.json()) as { server?: { version?: string; build?: string } };
      if (v.server?.version) serverVersion = releaseLabel(v.server.build ? { ui: v.server.version, build: v.server.build } : { ui: v.server.version });
    }
  } catch {
    // shown as unknown; never blocks the app
  }
  setText("version", `UI ${releaseLabel({ ui: UI_VERSION, build: UI_BUILD })} · server ${serverVersion}`);
}
setText("version", `UI ${releaseLabel({ ui: UI_VERSION, build: UI_BUILD })} · server —`);

if (!token) showBanner("Read-only view. STOP still works.");
// Installable app shell. Service workers need HTTPS (or localhost); over plain
// http on the LAN the page still works, it just cannot be installed or launched offline.
// The version check runs either way.
updates.start();
client.connect();
void loadInitialEvents().finally(() => { live = true; });
void loadSessions();
setInterval(render, 250); // keeps the staleness indicator honest when frames stop
