// The recordings panel: record, keep, open in the player, replay, delete.
import { slug } from "./hints-text.js";
import { Player } from "./player.js";
import { best, clock, counts, expiry, modelName, reasons, size, sourceName, summary } from "./recordings-text.js";
import { goTo, watchTabs, type Place } from "./tabs.js";
import type { Listing, Recording, SimState } from "./types.js";

export type Post = (path: string, body: object) => Promise<Record<string, unknown> | null>;
const $ = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;
const THUMBNAILS = 4;

function button(action: string, id: string, label: string, more = ""): string {
  return `<button type="button" data-hint="clip-${action}" data-action="${action}" data-id="${id}" ${more}>${label}</button>`;
}

export const pictureUrl = (clip: string, i: number): string => `/api/recordings/picture.jpg?clip=${clip}&i=${i}`;

export class RecordingsPanel {
  private listing: Listing | null = null;
  private revision = -1;
  private loading = false;
  private state: SimState | null = null;
  private readonly open = new Set<string>();
  private confirming = ""; // id whose delete button was tapped once
  private readonly last = new Map<string, string>();
  readonly player: Player;
  private start: { clip: string | null; i: number } = { clip: null, i: 0 }; // where the next opened recording starts

  constructor(private readonly post: Post) {
    this.player = new Player(post, (id, from) => this.replay(id, from));
    watchTabs((place) => this.show(place));
    $("record").addEventListener("click", () => void post("/api/record", { on: this.state?.recording === null }));
    $("keep-moment").addEventListener("click", async () => {
      const button = $<HTMLButtonElement>("keep-moment");
      if (await post("/api/keep-moment", {}) === null) return;
      button.textContent = "Kept";
      window.setTimeout(() => { button.textContent = "Keep this moment"; }, 1500);
    });
    $("keep-all").addEventListener("click", () => void post("/api/keep-moment", { all: true }));
    $("replay-stop").addEventListener("click", () => void post("/api/replay", {}));
    $("recordings-list").addEventListener("click", (e) => this.act(e));
    $("recordings-list").addEventListener("toggle", (e) => {
      const details = e.target as HTMLDetailsElement, id = details.dataset["recording"];
      if (id) this.open[details.open ? "add" : "delete"](id);
    }, true);
    for (const name of ["auto_days", "plain_days", "marked_days", "max_gb"]) {
      const field = $<HTMLInputElement>(name);
      field.addEventListener("change", async () => {
        if (field.value !== "") await post("/api/recordings/limits", { [name]: Number(field.value) });
        this.revision = -1; // show the value that is really in force
      });
    }
    $("auto_record").addEventListener("change", () => void post("/api/recordings/limits", { auto_record: $<HTMLInputElement>("auto_record").checked }));
  }

  /** The address says which recording is open, so Back and reloading the page work. */
  private show({ tab, item }: Place): void {
    if (tab !== "recordings") return this.player.leave();
    if (item === null) this.player.close();
    else if (item !== this.player.id) void this.player.open(item, this.start.clip, this.start.i);
    this.start = { clip: null, i: 0 };
    $("recordings-page").hidden = this.player.id !== null;
  }

  private replay(id: string, from: number): void {
    void this.post("/api/replay", { id, from, repeat: $<HTMLInputElement>("repeat").checked });
    goTo("live");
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
    if (action === "open") {
      this.start = { clip: el.dataset["clip"] ?? null, i: Number(el.dataset["i"] ?? 0) };
      goTo("recordings", id);
    }
    else if (action === "replay") this.replay(id, Number(el.dataset["from"] ?? 0));
    else if (action === "keep") void this.post("/api/recordings/keep", { id, keep: el.getAttribute("aria-pressed") !== "true" });
    else if (action === "delete") void this.post("/api/recordings/delete", { id });
    this.renderList();
  }

  render(s: SimState): void {
    this.state = s;
    const recording = s.recording, replay = s.replay;
    $("record").textContent = recording ? "Stop recording" : "Record";
    $<HTMLButtonElement>("record").disabled = replay !== null;
    $("recording-bar").hidden = recording === null;
    $("keep-all").hidden = recording?.keeping ?? false;
    if (recording) {
      $("recording-now").textContent = `Recording${recording.auto ? " the iPhone" : ""} ${clock(recording.seconds)}, ${size(recording.bytes)}` +
        (recording.keeping ? ", kept" : recording.auto ? `, deleted ${this.autoDays()}` : "") +
        (recording.dropped ? `, ${recording.dropped} pictures lost to a slow disk` : "");
    }
    $("replay-bar").hidden = replay === null;
    if (replay) $("replay-text").textContent = `Replaying a recording: ${clock(replay.t)} of ${clock(replay.end_s)}. The live camera is ignored.`;
    this.player.render(s);
    const job = s.rerun?.running ? ` (${Math.round(s.rerun.progress * 100)}%)` : ""; // work goes on while another page is open
    $("tabs").querySelector('[data-tab="recordings"]')!.textContent = `Recordings${job}`;
    if (s.recordings_revision !== this.revision && !this.loading) void this.load(s.recordings_revision);
  }

  private autoDays(): string {
    const days = this.listing?.limits.auto_days ?? 1;
    return days === 1 ? "tomorrow" : `after ${days} days`;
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
    const now = Date.now() / 1000;
    $("used").textContent = list.used_bytes === 0 ? "Nothing recorded yet." : `${size(list.used_bytes)} of ${list.limits.max_gb} GB used.`;
    for (const name of ["auto_days", "plain_days", "marked_days", "max_gb"] as const) {
      const field = $<HTMLInputElement>(name);
      if (field !== document.activeElement) field.value = String(list.limits[name]);
    }
    $<HTMLInputElement>("auto_record").checked = list.limits.auto_record;
    this.html("recordings-list", list.recordings.map((r) => this.recording(r, now)).join(""));
  }

  private recording(r: Recording, now: number): string {
    const when = new Date(r.created * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    const kept = r.clips.every((c) => c.keep);
    const shots = best(r, THUMBNAILS).map((b) =>
      `<button type="button" class="thumb" data-hint="shot" data-action="open" data-id="${r.id}" data-clip="${b.clip.id}" data-i="${b.i}">
        <img src="${pictureUrl(b.clip.id, b.i)}" alt="" loading="lazy"><span>${b.label}</span></button>`).join("");
    const results = r.runs.map((run) => `<li><span data-hint="result-line"><b>${run.id === "live" ? "Live" : "Rerun"}, ${modelName(run.model)}${run.id === "live" ? "" : run.every ? ", every picture" : ", at live speed"}</b> ${counts(run.summary)}</span></li>`).join("");
    const next = Math.min(...r.clips.map((c) => c.expires_at ?? Infinity));
    const clips = r.clips.map((c) => `<li>
      <span class="when">${clock(c.start_s)} to ${clock(c.start_s + c.duration_s)}</span>
      <span class="why">${reasons(c.marks).map((x) => `<i data-hint="reason-${slug(x)}">${x}</i>`).join("")}<small>${counts(c.summary)}; ${expiry(c, now)}</small></span>
      <span class="row">${button("open", r.id, "Open", `data-clip="${c.id}" data-i="0"`)}
      ${button("keep", c.id, c.keep ? "Kept" : "Keep", `aria-pressed="${c.keep}"`)}${this.deleteButton(c.id)}</span></li>`).join("");
    return `<li class="recording"><div class="shots">${shots}</div><div>
      <div class="row"><b>${when}</b>${sourceName(r.source) ? `<i class="tag" data-hint="source-tag">${sourceName(r.source)}</i>` : ""}<span>${summary(r)}</span><small data-hint="expiry">${kept ? "" : expiry({ expires_at: next }, now)}</small></div>
      <ul class="results">${results}</ul>
      <div class="row">${button("open", r.id, "Open", `class="primary"`)}${button("replay", r.id, "Replay in the simulator", `data-from="0"`)}
      ${button("keep", r.id, kept ? "Kept" : "Keep all", `aria-pressed="${kept}"`)}${this.deleteButton(r.id)}</div>
      <details data-recording="${r.id}" ${this.open.has(r.id) ? "open" : ""}><summary data-hint="parts">${r.clips.length === 1 ? "1 part" : `${r.clips.length} parts`}</summary><ol>${clips}</ol></details></div></li>`;
  }
}
