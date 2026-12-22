// The page the iPhone opens: its back camera becomes the simulator's camera.
import { UI_BUILD, UI_VERSION } from "../build-info.js";
import { FPS, FrameSender, cameraProblem } from "./capture.js";

const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;
const video = $<HTMLVideoElement>("video");
const button = $<HTMLButtonElement>("go");
const status = $("status");
const quality = $<HTMLSelectElement>("quality");
const key = location.hash.slice(1);
const version = `${UI_VERSION}+${UI_BUILD}`;
const headers = { "X-Tiri-Key": key, "X-Tiri-Version": version };
let stream: MediaStream | null = null;
let lock: WakeLockSentinel | null = null;

const sender = new FrameSender(video, headers, (problem) => {
  if (stream === null) return; // the answer to the last picture came after Stop
  const recording = !sender.recording ? "The laptop is not recording."
    : sender.autoDays !== null ? `The laptop is recording and deletes it ${sender.autoDays === 1 ? "tomorrow" : `after ${sender.autoDays} days`}, unless you keep it there.` : "The laptop is recording.";
  status.textContent = problem ?? `Sending, ${sender.sent} pictures so far. ${recording} Keep this page open.`;
  $("old").hidden = sender.serverUi === null || sender.serverUi === version;
  status.dataset["tone"] = problem === null ? "ok" : "bad";
});

async function keepAwake(): Promise<void> {
  try {
    lock = await navigator.wakeLock.request("screen");
  } catch {
    lock = null; // the screen may dim; sending still works while it is on
  }
}

/** What the camera really delivers; Safari picks the nearest it has. */
function showCamera(): void {
  const s = stream?.getVideoTracks()[0]?.getSettings();
  $("camera-now").textContent = !s ? "" :
    `Camera now: ${s.width ?? "?"} x ${s.height ?? "?"}${s.frameRate ? `, ${Math.round(s.frameRate)} pictures a second` : ""}.`;
}

function constraints(): MediaTrackConstraints {
  const [width, height] = quality.value.split("x").map(Number) as [number, number];
  return { width: { ideal: width }, height: { ideal: height }, frameRate: { ideal: FPS, max: 30 } };
}

function stop(): void {
  const wasOn = stream !== null;
  void sender.stop().then(() => { // tell the laptop only after the last picture, so its recording ends here
    if (wasOn && stream === null) return fetch("/api/stopped", { method: "POST", body: "", headers, keepalive: true }).catch(() => undefined);
    return undefined;
  });
  // The settings belong to this one use of the camera: stopping gives the camera back as it was.
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  showCamera();
  void lock?.release();
  button.textContent = "Start camera";
  status.textContent = "Camera is off.";
  status.dataset["tone"] = "";
}

async function start(): Promise<void> {
  button.disabled = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { facingMode: { ideal: "environment" }, ...constraints() },
    });
    video.srcObject = stream;
    await video.play();
    sender.start();
    showCamera();
    await keepAwake();
    button.textContent = "Stop camera";
  } catch (err) {
    stop();
    status.textContent = cameraProblem(err);
    status.dataset["tone"] = "bad";
  } finally {
    button.disabled = false;
  }
}

button.addEventListener("click", () => { if (stream === null) void start(); else stop(); });
quality.addEventListener("change", async () => {
  try {
    await stream?.getVideoTracks()[0]?.applyConstraints(constraints());
  } catch {
    stop(); // this camera cannot change while it runs; the next start uses the choice
  }
  showCamera();
});
$("reload").addEventListener("click", () => location.reload());
$("version").textContent = `Page version ${UI_VERSION} (${UI_BUILD.slice(0, 7)})`;
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && stream !== null) {
    void video.play();
    void keepAwake();
  }
});
if (key === "") {
  status.textContent = "This link has no key. Scan the QR code in the simulator again.";
  status.dataset["tone"] = "bad";
  button.disabled = true;
} else if (navigator.mediaDevices === undefined) {
  status.textContent = "Safari gives this page no camera. Use the https:// link from the QR code.";
  status.dataset["tone"] = "bad";
  button.disabled = true;
}
