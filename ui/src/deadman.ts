// Hold-to-play (owner deadman). While held, sends {"type":"deadman","held":true}
// every HEARTBEAT_MS. The server treats a heartbeat older than 300 ms, a release
// message or a closed socket as release, and release latches a stop.

export const HEARTBEAT_MS = 100;

export interface Timer {
  setInterval(fn: () => void, ms: number): unknown;
  clearInterval(handle: unknown): void;
}

export class Deadman {
  private handle: unknown = null;
  private heldState = false;

  constructor(
    private readonly send: (held: boolean) => boolean,
    private readonly timer: Timer,
    private readonly onChange: (held: boolean) => void = () => {},
  ) {}

  get held(): boolean {
    return this.heldState;
  }

  press(): void {
    if (this.heldState) return;
    this.heldState = true;
    this.onChange(true);
    this.beat();
    this.handle = this.timer.setInterval(() => this.beat(), HEARTBEAT_MS);
  }

  release(): void {
    if (!this.heldState) return;
    this.heldState = false;
    if (this.handle !== null) this.timer.clearInterval(this.handle);
    this.handle = null;
    this.send(false);
    this.onChange(false);
  }

  private beat(): void {
    // If the socket cannot carry the heartbeat, let go: the server will see a
    // missing heartbeat anyway, and the UI must not claim a hold it lost.
    if (!this.send(true)) this.release();
  }
}
