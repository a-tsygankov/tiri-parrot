// Live simulator page: feeds camera pictures in, shows how the robot decides.
import { FrameSender, cameraProblem } from "./capture.js";
import { STATE_COLOURS, WINDOW_S, scene, timeline, type Sample } from "./draw.js";
import { checks, comparisonText, eventText, headline, robotCameraText, rules, stages } from "./explain.js";
import { watchHints } from "./hints.js";
import { slug } from "./hints-text.js";
import { RulesPanel } from "./recognition-rules.js";
import { RecordingsPanel } from "./recordings.js";
import { OWN_ID, short, watchVersion } from "./version.js";
import type { SimState } from "./types.js";

const $ = <T extends Element = HTMLElement>(id: string): T => document.getElementById(id) as unknown as T;
const all = <T extends Element>(selector: string): T[] => [...document.querySelectorAll<T>(selector)];

let state: SimState | null = null;
let shownFrame = 0;
let shownClean = 0;
let lastEvent = 0;
let lastCue: number | null = null;
let filling = false; // the settings form is being filled from the server
const touched = new Map<Element, number>(); // controls just changed here; the server's next states may be older
const samples: Sample[] = [];
const sounds: number[] = [];

// ---- talking to the simulator

const problems = new Map<string, string>();
function problem(topic: string, text: string | null): void {
  if (text === null) problems.delete(topic);
  else problems.set(topic, text);
  $("problem").hidden = problems.size === 0;
  $("problem").textContent = [...problems.values()].join(" ");
}

async function post(path: string, body: object): Promise<Record<string, unknown> | null> {
  try {
    const reply = await fetch(path, { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
    const data = await reply.json() as Record<string, unknown>;
    if (!reply.ok) throw new Error(String(data["error"]));
    problem("command", null);
    return data;
  } catch (err) {
    problem("command", err instanceof Error ? err.message : String(err));
    return null;
  }
}

function connect(): void {
  const events = new EventSource("/api/state");
  events.onopen = () => version.check(); // the simulator may have been restarted with a newer page
  events.onmessage = (e) => {
    problem("server", null);
    state = JSON.parse(e.data as string) as SimState;
    render(state);
  };
  events.onerror = () => problem("server", "The simulator is not running. Start it again; this page reconnects by itself.");
}

// ---- drawing

function escape(text: string): string {
  return text.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
}

function html(id: string, markup: string): void { // touch the page only when something changed
  const el = $(id) as HTMLElement & { last?: string };
  if (el.last !== markup) {
    el.innerHTML = markup;
    el.last = markup;
  }
}

function boxes(s: SimState): string {
  const { width, height } = s.frame!;
  const size = Math.max(width, height) / 32;
  const rect = (b: number[], kind: string, label: string): string => {
    const [x, y, w, h] = [b[0]! * width, b[1]! * height, b[2]! * width, b[3]! * height];
    return `<rect class="${kind}" x="${x}" y="${y}" width="${w}" height="${h}"/>` +
      (label ? `<text x="${x + 4}" y="${Math.max(size, y - 5)}" font-size="${size}">${label}</text>` : "");
  };
  const likely = s.verdict?.accepted ? s.detections.find((d) => Math.abs(d.confidence - s.verdict!.confidence) < 0.002) : undefined;
  return s.detections.map((d) => rect(d.box, "raw", d === likely ? `likely cat ${Math.round(d.confidence * 100)}%` : "")).join("") + s.tracks.map((t) =>
    rect(t.box, t.id === s.target_id ? "target" : "track",
      `#${t.id} cat ${Math.round(t.confidence * 100)}% ${t.distance_m.toFixed(1)} m`)).join("");
}

function renderFrame(s: SimState): void {
  if (s.frame === null || s.frame.seq === shownFrame) return;
  if (!shownFrame && s.replay === null) $<HTMLDetailsElement>("source").open = false; // a camera works; make room
  shownFrame = s.frame.seq;
  const next = new Image();
  next.onload = () => { // picture and boxes change together, so they always match
    const shown = $<HTMLImageElement>("frame");
    shown.src = next.src;
    shown.hidden = false;
    $("no-frame").hidden = true;
    $("boxes").setAttribute("viewBox", `0 0 ${s.frame!.width} ${s.frame!.height}`);
    html("boxes", boxes(s));
    shown.dataset["seq"] = String(s.frame!.seq);
  };
  next.src = `/api/frame.jpg?seq=${s.frame.seq}`;
}

function renderParrot(s: SimState): void {
  const on = s.settings.parrot, c = s.comparison;
  $("clean-side").hidden = !on;
  $("parrot-caption").hidden = !on;
  $("comparison").hidden = !on;
  $("presets").hidden = !on;
  $("pictures").classList.toggle("both", on);
  if (!on) return;
  const current = s.settings as unknown as Record<string, number>;
  html("presets", Object.entries(s.presets).map(([name, look]) =>
    `<button type="button" data-preset="${name}" data-hint="preset-${slug(name)}" aria-pressed="${Object.entries(look).every(([k, v]) => current[`parrot_${k}`] === v)}">${name}</button>`).join(""));
  $("comparison").textContent = comparisonText(c);
  if (c.seq === shownClean || c.seq === 0) return;
  shownClean = c.seq;
  const next = new Image();
  next.onload = () => {
    const [w, h] = [next.naturalWidth, next.naturalHeight], size = Math.max(w, h) / 24;
    $<HTMLImageElement>("clean").src = next.src;
    $("clean-boxes").setAttribute("viewBox", `0 0 ${w} ${h}`);
    html("clean-boxes", c.boxes.map(({ box: [x, y, bw, bh], confidence }) =>
      `<rect class="target" x="${x * w}" y="${y * h}" width="${bw * w}" height="${bh * h}"/>
       <text x="${x * w + 4}" y="${Math.max(size, y * h - 5)}" font-size="${size}">cat ${Math.round(confidence * 100)}%</text>`).join(""));
  };
  next.src = `/api/clean.jpg?seq=${c.seq}`;
}

function renderRobotCamera(s: SimState): void {
  const r = s.robot_camera, on = r.state !== "off", chosen = s.settings.source === "robot";
  $("robot-go").textContent = on ? "Disconnect" : "Connect";
  $("robot-text").textContent = robotCameraText(s);
  problem("robot", r.problem);
  // these pictures come from the Parrot; there is nothing to imitate
  document.querySelector<HTMLInputElement>('[data-switch="parrot"]')!.disabled = chosen;
  if (chosen && shownSource !== "robot" && performance.now() > sourceAsked + 700) showSource("robot"); // the page was loaded again
  if (chosen) $("source-now").textContent = `: Parrot robot${r.battery === null ? "" : `, battery ${r.battery}%`}`;
}

function renderSettings(s: SimState): void {
  filling = true;
  const models = document.querySelector<HTMLSelectElement>('[data-setting="detector"]')!;
  const names: Record<string, string> = { "rtdetr": "RT-DETR", "rfdetr-nano": "RF-DETR Nano (best in poor light)", "yolox-tiny": "YOLOX Tiny", "yolox-nano": "YOLOX Nano (fastest)" };
  const options = s.detectors.map((d) =>
    `<option value="${d.name}" ${d.problem ? "disabled" : ""}>${names[d.name] ?? d.name}${d.problem ? ", not installed" : ""}</option>`).join("");
  if (models.dataset["options"] !== options) {
    models.innerHTML = options;
    models.dataset["options"] = options;
  }
  const values = s.settings as unknown as Record<string, string | number | boolean>;
  for (const el of all<HTMLInputElement | HTMLSelectElement>("[data-setting]")) {
    if (el !== document.activeElement && (touched.get(el) ?? 0) < performance.now()) el.value = String(values[el.dataset["setting"]!]);
  }
  for (const el of all<HTMLInputElement>("[data-switch]")) {
    if ((touched.get(el) ?? 0) < performance.now()) el.checked = values[el.dataset["switch"]!] === true;
  }
  filling = false;
}

function renderVersions(s: SimState): void {
  const v = s.versions;
  $("versions").textContent = `This page ${short(OWN_ID)}. Simulator ${short(v.server)}. iPhone page ${v.phone === null ? "not connected" : short(v.phone)}.`;
  problem("phone version", v.phone === null || v.phone === v.ui ? null : "The page on the iPhone is out of date. Reload it there.");
}

function render(s: SimState): void {
  renderVersions(s);
  $("headline").textContent = headline(s);
  $("play").textContent = s.play.on ? "Stop" : "Play";
  problem("detector", s.detector_error && s.detector_error !== "loading" ? `Recognition is off: ${s.detector_error}.` : null);
  renderFrame(s);
  renderParrot(s);
  renderRobotCamera(s);
  panel.render(s);
  rulesPanel.render(s);
  problem("record", s.record_problem && `Recording stopped: ${s.record_problem}.`);
  problem("replay", s.replay_problem && `Replay stopped: ${s.replay_problem}.`);
  html("scene", scene(s));
  const current = s.play.decision?.state ?? "";
  html("states", Object.entries(STATE_COLOURS).map(([name, colour]) =>
    `<li data-hint="state-${name}" class="${name === current ? "on" : ""}" style="--state:${colour}">${name}</li>`).join(""));
  html("stages", stages(s).map((x) =>
    `<li data-tone="${x.tone}" data-hint="stage-${slug(x.title)}"><span>${x.title}</span><b>${escape(x.value)}</b><span>${escape(x.detail)}&nbsp;</span></li>`).join(""));
  html("rules", rules(s).map((r) => `<li data-hint="won-${r.id}" class="${r.chosen ? "on" : ""}">${r.title}<span>${r.detail}</span></li>`).join(""));
  html("checks", checks(s).map((c) => `<li data-hint="check-${c.id}" class="${c.ok ? "" : "fail"}">${c.title}<span>${c.detail}</span></li>`).join(""));
  renderSettings(s);
  const share = s.rates.too_old_share;
  $("too-old").textContent = share === null ? "" :
    `The real robot stops when a result is older than ${s.limits.robot_max_age_s} s. With this camera and model that was the case ${Math.round(share * 100)}% of the last 10 s.`;

  samples.push({ t: s.t, distance: s.cat_status === "present" || s.cat_status === "likely" ? s.observation?.distance_m ?? null : null, state: s.play.decision?.state ?? null });
  while (samples.length && samples[0]!.t < s.t - WINDOW_S) samples.shift();
  while (sounds.length && sounds[0]! < s.t - WINDOW_S) sounds.shift();
  html("timeline", timeline(samples, sounds, s.t, s));

  if ((s.events.at(-1)?.n ?? 0) < lastEvent) { // the simulator restarted
    lastEvent = 0;
    $("events").replaceChildren();
    samples.length = 0;
    sounds.length = 0;
  }
  for (const e of s.events) if (e.n > lastEvent) log(e.t, eventText(e.kind, e.text));
  lastEvent = s.events.at(-1)?.n ?? lastEvent;

  if (lastCue !== null && s.cue.n !== lastCue) {
    if (s.cue.action === "play" && s.cue.clip !== null) {
      speaker.src = `/api/sounds/${s.cue.clip}.wav`;
      speaker.volume = s.cue.gain;
      void speaker.play().catch(() => undefined);
    } else speaker.pause();
  }
  lastCue = s.cue.n;
}

function log(t: number, text: string): void {
  const item = document.createElement("li");
  const time = document.createElement("time");
  time.textContent = `${t.toFixed(1)} s`;
  item.append(time, text);
  $("events").prepend(item);
  while ($("events").childElementCount > 100) $("events").lastElementChild!.remove();
}

// ---- camera

watchHints($<HTMLSelectElement>("hint-language"));
const version = watchVersion();
const speaker = new Audio();
const panel = new RecordingsPanel(post);
const rulesPanel = new RulesPanel(post, (sets) => panel.player.useRules(sets));
const video = $<HTMLVideoElement>("video");
const sender = new FrameSender(video, {}, (text) => problem("camera", text));
let stream: MediaStream | null = null;

function stopCamera(): void {
  void sender.stop();
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  video.srcObject = null;
  if (video.src) {
    URL.revokeObjectURL(video.src);
    video.removeAttribute("src");
    video.load();
  }
  video.hidden = true;
  $("camera-go").textContent = "Start camera";
  problem("camera", null);
}

async function listCameras(): Promise<void> {
  const select = $<HTMLSelectElement>("camera"), chosen = select.value;
  const cameras = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput" && d.deviceId);
  if (!cameras.length) return; // names appear only after the first permission
  select.replaceChildren(...cameras.map((c, i) => new Option(c.label || `Camera ${i + 1}`, c.deviceId)));
  if (cameras.some((c) => c.deviceId === chosen)) select.value = chosen;
}

async function startCamera(): Promise<void> {
  stopCamera();
  const id = $<HTMLSelectElement>("camera").value;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { ...(id ? { deviceId: { exact: id } } : {}), width: { ideal: 1280 }, height: { ideal: 720 } },
    });
    video.srcObject = stream;
    await video.play();
    sender.start();
    $("camera-go").textContent = "Stop camera";
    await listCameras();
    $<HTMLSelectElement>("camera").value = stream.getVideoTracks()[0]?.getSettings().deviceId ?? id;
  } catch (err) {
    stopCamera();
    problem("camera", cameraProblem(err));
  }
}

let shownSource = "";
let sourceAsked = -Infinity; // the server's next states may still name the old one
function showSource(name: string): void {
  shownSource = name;
  for (const b of all<HTMLElement>("[data-source]")) b.setAttribute("aria-pressed", String(b.dataset["source"] === name));
  for (const pane of ["camera", "phone", "robot", "file"]) $(`pane-${pane}`).hidden = pane !== name;
  $("source-now").textContent = `: ${document.querySelector(`[data-source="${name}"]`)!.textContent}`;
}

for (const b of all<HTMLElement>("[data-source]")) {
  b.addEventListener("click", () => {
    stopCamera();
    sourceAsked = performance.now();
    showSource(b.dataset["source"]!);
    const name = b.dataset["source"]!;
    void post("/api/settings", { source: name === "phone" || name === "robot" ? name : "browser" });
  });
}
$("robot-go").addEventListener("click", () => void post("/api/robot-camera", { on: state?.robot_camera.state === "off" }));
$("camera-go").addEventListener("click", () => { if (stream) stopCamera(); else void startCamera(); });
$("camera").addEventListener("change", () => { if (stream) void startCamera(); });
$<HTMLInputElement>("file").addEventListener("change", async (e) => {
  const file = (e.target as HTMLInputElement).files?.[0];
  if (!file) return;
  stopCamera();
  video.src = URL.createObjectURL(file);
  video.hidden = false;
  try {
    await video.play();
    sender.start();
  } catch {
    problem("camera", "This browser cannot play that video. Try an .mp4 (H.264) file.");
  }
});

async function phonePane(): Promise<void> {
  const phone = await (await fetch("/api/phone")).json() as { links: string[]; qr: string } | null;
  $("phone-on").hidden = phone === null;
  $("phone-off").hidden = phone !== null;
  if (phone) {
    $("qr").innerHTML = phone.qr;
    $("phone-links").textContent = phone.links.join("  ");
  }
  if (state?.settings.source !== "robot") showSource(phone ? "phone" : "camera");
}

// ---- microphone: level and loud sounds only, nothing leaves the page

const LOUD_DB = 18; // above the running background level
async function startMic(): Promise<void> {
  try {
    const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    const audio = new AudioContext(), meter = audio.createAnalyser();
    meter.fftSize = 2048;
    audio.createMediaStreamSource(mic).connect(meter);
    const data = new Float32Array(meter.fftSize);
    let background = -60, quietUntil = performance.now() + 1500; // let the background settle first
    $<HTMLButtonElement>("mic").disabled = true;
    $("mic").textContent = "Microphone on";
    window.setInterval(() => {
      meter.getFloatTimeDomainData(data);
      const db = Math.max(-80, 10 * Math.log10(data.reduce((sum, v) => sum + v * v, 0) / data.length + 1e-12));
      $<HTMLMeterElement>("level").value = db;
      $("level-text").textContent = `${Math.round(db)} dB`;
      const now = performance.now();
      if (state && now > quietUntil && db > background + LOUD_DB) {
        quietUntil = now + 1000;
        sounds.push(state.t);
        log(state.t, `loud sound, ${Math.round(db - background)} dB above background`);
      }
      background += (db - background) * (now < quietUntil ? 0.1 : 0.02);
    }, 50);
  } catch (err) {
    problem("mic", err instanceof DOMException && err.name === "NotAllowedError" ? "Microphone access was refused." : String(err));
  }
}

// ---- controls

$("mic").addEventListener("click", () => void startMic());
$("play").addEventListener("click", () => void post("/api/play", { on: !state?.play.on }));
$("put-back").addEventListener("click", () => void post("/api/put-back", {}));
$("calibrate").addEventListener("click", () => void post("/api/calibrate", { distance_m: $<HTMLInputElement>("distance").valueAsNumber }));
for (const el of all<HTMLInputElement | HTMLSelectElement>("[data-setting]")) {
  el.addEventListener("change", () => {
    if (filling || el.value === "") return;
    touched.set(el, performance.now() + 700);
    void post("/api/settings", { [el.dataset["setting"]!]: el instanceof HTMLSelectElement ? el.value : Number(el.value) });
  });
}
$("presets").addEventListener("click", (e) => {
  const name = (e.target as HTMLElement).dataset["preset"], look = name && state?.presets[name];
  if (look) void post("/api/settings", Object.fromEntries(Object.entries(look).map(([k, v]) => [`parrot_${k}`, v])));
});
for (const el of all<HTMLInputElement>("[data-switch]")) {
  el.addEventListener("change", () => {
    touched.set(el, performance.now() + 700);
    void post("/api/settings", { [el.dataset["switch"]!]: el.checked });
  });
}
for (const b of all<HTMLElement>("[data-verdict]")) {
  b.addEventListener("click", async () => {
    const saved = await post("/api/mark", { verdict: b.dataset["verdict"], seq: Number($("frame").dataset["seq"] ?? 0) });
    $("mark-note").textContent = saved ? "Saved in local/sim/marks" : "";
  });
}
$("scene").setAttribute("viewBox", "-3.4 -3.7 6.8 6");
$("timeline").setAttribute("viewBox", "0 0 400 150");
$("timeline").setAttribute("preserveAspectRatio", "none");
void phonePane();
void listCameras();
connect();
