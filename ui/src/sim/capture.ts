// Sends pictures from a <video> element to the simulator, one at a time: the next
// frame leaves only after the previous one was accepted, so a slow link lowers the
// frame rate and never builds a queue of old pictures.
export const FPS = 15;

export class FrameSender {
  private readonly canvas = document.createElement("canvas");
  private timer: number | undefined;
  private sending: Promise<void> | null = null;
  private longSide = 640; // the simulator asks for more when it imitates the robot's camera
  sent = 0;
  recording = false; // the simulator is storing these pictures
  autoDays: number | null = null; // ... by itself, and deletes them after so many days
  serverUi: string | null = null; // version of the pages the simulator has now

  constructor(private readonly video: HTMLVideoElement, private readonly headers: Record<string, string>,
              private readonly onResult: (problem: string | null) => void) {}

  start(): void {
    void this.stop();
    this.timer = window.setInterval(() => {
      const v = this.video;
      if (this.sending || v.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || v.paused || v.ended || !v.videoWidth) return;
      this.sending = this.send().finally(() => { this.sending = null; });
    }, 1000 / FPS);
  }

  /** Resolves once the last picture has left. */
  async stop(): Promise<void> {
    window.clearInterval(this.timer);
    this.timer = undefined;
    await this.sending;
  }

  private async send(): Promise<void> {
    const v = this.video;
    try {
      const scale = Math.min(1, this.longSide / Math.max(v.videoWidth, v.videoHeight));
      this.canvas.width = Math.round(v.videoWidth * scale);
      this.canvas.height = Math.round(v.videoHeight * scale);
      this.canvas.getContext("2d")!.drawImage(v, 0, 0, this.canvas.width, this.canvas.height);
      const jpeg = await new Promise<Blob | null>((done) => this.canvas.toBlob(done, "image/jpeg", 0.85));
      if (jpeg === null) throw new Error("the browser could not encode a picture");
      const reply = await fetch("/api/frame", { method: "POST", body: jpeg, headers: this.headers });
      const data = await reply.json() as { used?: boolean; long_side?: number; recording?: boolean; auto_days?: number | null; ui?: string | null; replaying?: boolean; error?: string };
      if (!reply.ok) throw new Error(data.error ?? `error ${reply.status}`);
      this.sent += 1;
      this.longSide = data.long_side ?? this.longSide;
      this.recording = data.recording ?? false;
      this.autoDays = data.auto_days ?? null;
      this.serverUi = data.ui ?? null;
      this.onResult(data.used || data.replaying ? null : "The simulator is using another camera. Choose this one there.");
    } catch (err) {
      this.onResult(err instanceof Error ? err.message : String(err));
    }
  }
}

export function cameraProblem(err: unknown): string {
  const name = err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError") return "Camera access was refused. Allow it for this page and try again.";
  if (name === "NotFoundError") return "No camera found.";
  if (name === "NotReadableError") return "The camera is in use by another program.";
  return err instanceof Error ? err.message : String(err);
}
