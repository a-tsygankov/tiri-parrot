// The page the iPhone opens: its back camera becomes the simulator's camera.
import { FrameSender, cameraProblem } from "./capture.js";

const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;
const video = $<HTMLVideoElement>("video");
const button = $<HTMLButtonElement>("go");
const status = $("status");
const key = location.hash.slice(1);
let stream: MediaStream | null = null;
let lock: WakeLockSentinel | null = null;

const sender = new FrameSender(video, { "X-Tiri-Key": key }, (problem) => {
  status.textContent = problem ?? `${sender.recording ? "Sending, and the laptop is recording" : "Sending"}. ${sender.sent} pictures so far. Keep this page open.`;
  status.dataset["tone"] = problem === null ? "ok" : "bad";
});

async function keepAwake(): Promise<void> {
  try {
    lock = await navigator.wakeLock.request("screen");
  } catch {
    lock = null; // the screen may dim; sending still works while it is on
  }
}

function stop(): void {
  sender.stop();
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  void lock?.release();
  button.textContent = "Start camera";
  status.textContent = "Camera is off.";
  status.dataset["tone"] = "";
}

async function start(): Promise<void> {
  button.disabled = true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: false, video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
    });
    video.srcObject = stream;
    await video.play();
    sender.start();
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
