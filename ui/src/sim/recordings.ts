// The recordings panel: record, keep, replay, compare, delete.
import { changes, clock, expiry, reasons, size, summary, table } from "./recordings-text.js";
import type { CompareReport, Listing, Recording, SimState } from "./types.js";

type Post = (path: string, body: object) => Promise<Record<string, unknown> | null>;
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;

function button(action: string, id: string, label: string, more = ""): string {
  return `<button type="button" data-action="${action}" data-id="${id}" ${more}>${label}</button>`;
}

export class RecordingsPanel {
  private listing: Listing | null = null;
  private revision = -1;
  private loading = false;
  private state: SimState | null = null;
  private readonly open = new Set<string>();
  private confirming = ""; // id whose delete button was tapped once
  private last = new Map<string, string>();

  constructor(private readonly post: Post) {
    $("record").addEventListener("click", () => void post("/api/record", { on: this.state?.recording === null }));
    $("keep-moment").addEventListener("click", async () => {
      const button = $<HTMLButtonElement>("keep-moment");
      if (await post("/api/keep-moment", {}) === null) return;
      button.textContent = "Kept";
      window.setTimeout(() => { button.textContent = "Keep this moment"; }, 1500);
    });
    $("replay-stop").addEventListener("click", () => void post("/api/replay", {}));
    $("recordings").addEventListener("click", (e) => this.act(e));
    $("compare").addEventListener("click", (e) => this.act(e));
    $("recordings").addEventListener("toggle", (e) => {
      const details = e.target as HTMLDetailsElement, id = details.dataset["recording"];
      if (id) this.open[details.open ? "add" : "delete"](id);
    }, true);
    for (const name of ["plain_days", "marked_days", "max_gb"]) {
      const field = $<HTMLInputElement>(name);
      field.addEventListener("change", async () => {
        if (field.value !== "") await post("/api/recordings/limits", { [name]: Number(field.value) });
        this.revision = -1; // show the value that is really in force
      });
    }
  }

  private act(e: Event): void {
    const el = (e.target as HTMLElement).closest<HTMLElement>("[data-action]");
    if (el === null) return;
    const id = el.dataset["id"]!, action = el.dataset["action"]!;
    if (action === "delete" && this.confirming !== id) {
      this.confirming = id;
      this.renderList();
      return;
    }
    this.confirming = "";
    if (action === "replay") {
      void this.post("/api/replay", { id, from: Number(el.dataset["from"] ?? 0), repeat: $<HTMLInputElement>("repeat").checked });
      $("picture").scrollIntoView({ block: "center", behavior: "smooth" });
    } else if (action === "compare") void this.post("/api/compare", { id });
    else if (action === "compare-stop") void this.post("/api/compare", {});
    else if (action === "keep") void this.post("/api/recordings/keep", { id, keep: el.getAttribute("aria-pressed") !== "true" });
    else if (action === "delete") void this.post("/api/recordings/delete", { id });
    this.renderList();
  }

  render(s: SimState): void {
    const before = this.state;
    this.state = s;
    const recording = s.recording, replay = s.replay;
    $("record").textContent = recording ? "Stop recording" : "Record";
    $<HTMLButtonElement>("record").disabled = replay !== null;
    $("recording-now").hidden = $("keep-moment").hidden = recording === null;
    if (recording) {
      $("recording-now").textContent = `Recording ${clock(recording.seconds)}, ${size(recording.bytes)}` +
        (recording.dropped ? `, ${recording.dropped} pictures lost to a slow disk` : "");
    }
    $("replay-bar").hidden = replay === null;
    if (replay) $("replay-text").textContent = `Replaying a recording: ${clock(replay.t)} of ${clock(replay.end_s)}. The live camera is ignored.`;
    if ((before?.compare?.running ?? false) !== (s.compare?.running ?? false) || (before?.replay?.id !== replay?.id)) this.renderList();
    this.renderCompare(s);
    if (s.recordings_revision !== this.revision && !this.loading) void this.load(s.recordings_revision);
  }

  private async load(revision: number): Promise<void> {
    this.loading = true;
    try {
      this.listing = await (await fetch("/api/recordings")).json() as Listing;
      this.revision = revision;
      this.renderList();
    } catch {
      // the simulator is gone; the page says so and the next state asks again
    } finally {
      this.loading = false;
    }
  }

  private html(id: string, markup: string): void {
    if (this.last.get(id) === markup) return;
    this.last.set(id, markup);
    const focused = document.activeElement as HTMLElement | null;
    const key = focused && $(id).contains(focused) ? `[data-action="${focused.dataset["action"]}"][data-id="${focused.dataset["id"]}"]` : null;
    $(id).innerHTML = markup;
    if (key !== null) $(id).querySelector<HTMLElement>(key)?.focus(); // redrawing must not lose the keyboard position
  }

  private deleteButton(id: string): string {
    return button("delete", id, this.confirming === id ? "Really delete?" : "Delete", this.confirming === id ? `class="danger"` : "");
  }

  private renderList(): void {
    const list = this.listing;
    if (list === null) return;
    const now = Date.now() / 1000, busy = this.state?.compare?.running ? "disabled" : "";
    $("used").textContent = `${size(list.used_bytes)} of ${list.limits.max_gb} GB used.`;
    if (list.used_bytes === 0) $("used").textContent = "Nothing recorded yet.";
    for (const [name, value] of Object.entries(list.limits)) {
      const field = $<HTMLInputElement>(name);
      if (field !== document.activeElement) field.value = String(value);
    }
    this.html("recordings", list.recordings.map((r) => this.recording(r, now, busy)).join(""));
  }

  private recording(r: Recording, now: number, busy: string): string {
    const when = new Date(r.created * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    const kept = r.clips.every((c) => c.keep);
    const clips = r.clips.map((c) => `<li>
      <span class="when">${clock(c.start_s)} to ${clock(c.start_s + c.duration_s)}</span>
      <span class="why">${reasons(c.marks).map((x) => `<i>${x}</i>`).join("")}<small>${expiry(c, now)}</small></span>
      <span class="row">${button("replay", c.id, "Replay", `data-from="${c.start_s}"`)}${button("compare", c.id, "Compare", busy)}
      ${button("keep", c.id, c.keep ? "Kept" : "Keep", `aria-pressed="${c.keep}"`)}${this.deleteButton(c.id)}</span></li>`).join("");
    return `<li class="recording"><div class="row"><b>${when}</b><span>${summary(r)}</span></div>
      <div class="row">${button("replay", r.id, "Replay", `data-from="0"`)}${button("compare", r.id, "Compare with current settings", busy)}
      ${button("keep", r.id, kept ? "Kept" : "Keep all", `aria-pressed="${kept}"`)}${this.deleteButton(r.id)}</div>
      <details data-recording="${r.id}" ${this.open.has(r.id) ? "open" : ""}><summary>${r.clips.length === 1 ? "1 part" : `${r.clips.length} parts`}</summary><ol>${clips}</ol></details></li>`;
  }

  private renderCompare(s: SimState): void {
    const job = s.compare;
    $("compare").hidden = job === null;
    if (job === null) return;
    if (job.running) {
      this.html("compare", `<h3>Comparing</h3><div class="row"><progress value="${job.progress}" max="1"></progress>
        <span>${Math.round(job.progress * 100)}%</span>${button("compare-stop", job.id, "Cancel")}</div>
        <p class="hint">This takes about as long as the recording, twice. Live recognition is slower meanwhile.</p>`);
      return;
    }
    const close = button("compare-stop", job.id, "Close");
    if (job.result === null) {
      const error = document.createElement("p");
      error.textContent = job.error === "cancelled" ? "Comparison cancelled." : `Comparison failed. ${job.error ?? ""}`;
      this.html("compare", `<div class="row">${error.outerHTML}${close}</div>`);
      return;
    }
    this.html("compare", this.report(job.id, job.result) + close);
  }

  private report(recording: string, report: CompareReport): string {
    const text = `<h3>Comparison over ${clock(report.seconds)}</h3><p>${changes(report)}</p>`;
    const rows = table(report).map((r) => `<tr><th scope="row">${r[0]}</th><td>${r[1]}</td><td>${r[2]}</td>${report.same ? "" : `<td>${r[3]}</td>`}</tr>`).join("");
    const gaps = report.differences.map((d) => `<li>${button("replay", recording, clock(d.t), `data-from="${Math.max(0, d.t - 1)}"`)}
      only the ${d.found_by === "first" ? "recorded" : "current"} settings found the cat, for ${d.seconds} s</li>`).join("");
    return `${text}<div class="scroll"><table><thead><tr><td></td><th scope="col">While recording</th><th scope="col">Recorded settings, replayed</th>
      ${report.same ? "" : `<th scope="col">Current settings, replayed</th>`}</tr></thead><tbody>${rows}</tbody></table></div>
      <p class="hint">The cat in the recording does not react to the replayed robot, so trust the recognition rows more than the robot rows.</p>
      ${gaps ? `<h3>Where they differ most</h3><ul class="gaps">${gaps}</ul>` : ""}`;
  }
}
