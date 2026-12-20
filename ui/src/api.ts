// REST + WebSocket client for the control server.
import type { ApiErrorBody, ClientMessage, FaultKind, Mode, ServerMessage, Status } from "./types.js";

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string, detail: string) {
    super(detail);
  }
}

export type LinkState = "connecting" | "live" | "offline";

export interface ClientHandlers {
  onMessage(msg: ServerMessage): void;
  onLink(state: LinkState): void;
}

export class ControlClient {
  private ws: WebSocket | null = null;
  private retryMs = 250;
  private closedByUser = false;

  constructor(
    private readonly wsUrl: string,
    private readonly handlers: ClientHandlers,
    private token: string | null,
  ) {}

  get hasToken(): boolean {
    return this.token !== null;
  }

  /** Use a new token (or none) and introduce it on the open socket. */
  setToken(token: string | null): void {
    this.token = token;
    if (token) this.sendWs({ type: "hello", token });
  }

  connect(): void {
    this.closedByUser = false;
    this.handlers.onLink("connecting");
    const ws = new WebSocket(this.wsUrl);
    this.ws = ws;
    ws.onopen = () => {
      this.retryMs = 250;
      this.handlers.onLink("live");
      if (this.token) this.sendWs({ type: "hello", token: this.token });
    };
    ws.onmessage = (ev) => {
      try {
        this.handlers.onMessage(JSON.parse(String(ev.data)) as ServerMessage);
      } catch {
        // ignore malformed frames
      }
    };
    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
      this.handlers.onLink("offline");
      if (!this.closedByUser) {
        setTimeout(() => this.connect(), this.retryMs);
        this.retryMs = Math.min(this.retryMs * 2, 4000);
      }
    };
  }

  close(): void {
    this.closedByUser = true;
    this.ws?.close();
  }

  /** Returns false when the socket is not open. */
  sendWs(msg: ClientMessage): boolean {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
    this.ws.send(JSON.stringify(msg));
    return true;
  }

  /** Stop over both channels; never throws. Returns true if either path worked. */
  async stop(): Promise<boolean> {
    const viaWs = this.sendWs({ type: "stop" });
    try {
      await this.post("/stop", { source: "ui" }, false);
      return true;
    } catch {
      return viaWs;
    }
  }

  async status(): Promise<Status> {
    const res = await fetch("/api/v1/status", { cache: "no-store" });
    return (await res.json()) as Status;
  }

  arm(mode?: Mode): Promise<Status> {
    return this.post("/session", mode ? { mode } : {}, true);
  }

  end(): Promise<Status> {
    return this.post("/session/end", {}, true);
  }

  rearm(): Promise<Status> {
    return this.post("/session/rearm", {}, true);
  }

  setSound(muted: boolean): Promise<Status> {
    return this.post("/sound", { muted }, true);
  }

  setFault(kind: FaultKind, active: boolean): Promise<Status> {
    return this.post("/sim/fault", { kind, active }, true);
  }

  private async post(path: string, body: unknown, auth: boolean): Promise<Status> {
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (auth) {
      if (!this.token) throw new ApiError(401, "unauthorized", "Open the app with the link the server printed");
      headers["Authorization"] = `Bearer ${this.token}`;
    }
    const res = await fetch(`/api/v1${path}`, { method: "POST", headers, body: JSON.stringify(body) });
    const data = (await res.json()) as Status | ApiErrorBody;
    if (!res.ok) {
      const err = data as ApiErrorBody;
      throw new ApiError(res.status, err.error, err.detail);
    }
    return data as Status;
  }
}
