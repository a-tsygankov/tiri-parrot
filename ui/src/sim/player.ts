// The recording player: exact scrubbing, every model's result for each picture, reruns and comparison.
import { STATE_COLOURS, scene } from "./draw.js";
import {
  RunView, around, comparison, confidence, confirmedLater, counted, differences, events, holes, lastAt, log, nearest, pictures, ruleChanges, sceneAt,
  type Band, type Picture, type PlayerEvent,
} from "./player-model.js";
import { changes, clock, exact, modelName, percent, sourceName } from "./recordings-text.js";
import { slug } from "./hints-text.js";
import { pictureUrl, type Post } from "./recordings.js";
import { traceText } from "./explain.js";
import { rerunOptions, rulesChoice } from "./rule-sets.js";
import { currentPlace, goTo } from "./tabs.js";
import type { Detail, PictureWhy, RulePart, RuleSets, SimState } from "./types.js";
import { FOUND, pictureHtml, runHtml, whereLost } from "./why.js";

const $ = <T extends Element = HTMLElement>(id: string): T => document.getElementById(id) as unknown as T;
const NEAR_ROW = 34, WHOLE_ROW = 24; // height of a model's row in the two strips
const GUTTER = 118, CACHE = 120, AHEAD = 12;
const FIRST = "#00a888", OTHER = "#e76624", HELD = "#9887ef", LIKELY = "#f2b134", MUTED = "#a6adbd", LINE = "#363b49";
const EVENT_SIGNS: Record<PlayerEvent["kind"], string> = { cat: "🐾", robot: "▶", stop: "■", mark: "★", settings: "⚙" };

export class Player {
  private readonly box = $("player");
  private detail: Detail | null = null;
  private shots: Picture[] = [];
  private views: RunView[] = [];
  private parts: RulePart[] = [];
  private gaps: Band[] = [];
  private events: PlayerEvent[] = [];
  private log: { t: number; text: string }[] = [];
  private first = "live";
  private other = "";
  private wanted = 0; // picture under the playhead
  private playhead = 0; // seconds; runs on between pictures while playing
  private playing = false;
  private loadingShot = false;
  private readonly images = new Map<number, Promise<HTMLImageElement>>();
  private clockAt = 0;
  private job: SimState["rerun"] | undefined; // undefined until the simulator has said
  private readonly whys = new Map<string, PictureWhy>(); // by run and picture
  private asked: string | null = null; // the picture whose reasons are open or on their way

  constructor(private readonly post: Post, private readonly replay: (id: string, from: number) => void) {
    $("player-scene").setAttribute("viewBox", "-3.4 -3.7 6.8 6");
    $("player-replay").addEventListener("click", () => this.replay(this.detail!.id, this.playhead));
    $("player-keep").addEventListener("click", async () => {
      await this.post("/api/recordings/keep", { id: this.detail!.id, keep: !this.kept() });
      await this.reload();
    });
    $("show-run").addEventListener("change", () => this.choose($<HTMLSelectElement>("show-run").value, this.other));
    $("other-run").addEventListener("change", () => this.choose(this.first, $<HTMLSelectElement>("other-run").value));
    $("zoom").addEventListener("change", () => this.draw());
    this.box.addEventListener("click", (e) => {
      const el = (e.target as HTMLElement).closest<HTMLElement>("[data-go],[data-t],[data-show],[data-remove]");
      if (el === null) return;
      if (el.dataset["go"]) this.go(el.dataset["go"]);
      if (el.dataset["t"]) this.seek(Number(el.dataset["t"]));
      if (el.dataset["show"]) this.choose(el.dataset["show"], this.first === el.dataset["show"] ? this.other : this.first);
      if (el.dataset["remove"]) void this.remove(el.dataset["remove"]);
    });
    document.addEventListener("keydown", (e) => { if (this.visible()) this.key(e); });
    for (const id of ["whole", "near"]) this.scrubbing($<HTMLCanvasElement>(id), id === "near");
    new ResizeObserver(() => this.draw()).observe($("lines"));
    $("why").addEventListener("click", () => this.why());
    $("why-go").addEventListener("click", () => {
      if (this.job?.running) void this.post("/api/rerun", {});
      else void this.post("/api/why-all", { id: this.detail!.id, run: this.first })
        .then((done) => { if (done === null) $("why-text").textContent = $("problem").textContent; });
    });
    $("rerun-go").addEventListener("click", () => {
      if (this.job?.running) void this.post("/api/rerun", {});
      else {
        void this.post("/api/rerun", { id: this.detail!.id, model: $<HTMLSelectElement>("rerun-model").value,
          every: $<HTMLSelectElement>("rerun-every").value === "every", rules: rulesChoice($<HTMLSelectElement>("rerun-rules").value), current: $<HTMLSelectElement>("rerun-settings").value === "current" })
          .then((done) => { if (done === null) $("rerun-text").textContent = $("problem").textContent; });
      }
    });
    $("rules-go").addEventListener("click", () => {
      if (this.job?.running) void this.post("/api/rerun", {});
      else void this.post("/api/rerun", { id: this.detail!.id, reuse: this.first, rules: rulesChoice($<HTMLSelectElement>("rules-choice").value) })
        .then((done) => { if (done === null) $("rules-text").textContent = $("problem").textContent; });
    });
    this.useRules(null);
  }

  /** The rule sets there are to choose from. */
  useRules(sets: RuleSets | null): void {
    this.parts = sets?.parts ?? [];
    for (const [id, recorded] of [["rules-choice", false], ["rerun-rules", true]] as const) {
      const list = $<HTMLSelectElement>(id), chosen = list.value;
      list.innerHTML = rerunOptions(sets, recorded);
      if ([...list.options].some((o) => o.value === chosen)) list.value = chosen;
    }
  }

  // ---- opening

  /** The open recording, or the one on its way. */
  get id(): string | null { return this.current; }
  private current: string | null = null;

  private visible = (): boolean => !this.box.hidden && currentPlace().tab === "recordings";

  /** Another page of the simulator is shown; this recording stays open. */
  leave(): void {
    this.setPlaying(false);
  }

  close(): void {
    this.setPlaying(false);
    this.images.clear();
    this.current = null;
    this.box.hidden = true;
  }

  async open(id: string, clip: string | null, i: number): Promise<void> {
    this.setPlaying(false);
    this.box.hidden = true;
    this.current = id;
    this.first = "live";
    this.other = "";
    this.images.clear();
    this.whys.clear();
    this.asked = null;
    if (!await this.fetch(id)) {
      if (this.current === id) goTo("recordings"); // the list shows what went wrong
      return;
    }
    this.box.hidden = false;
    $("whole").focus({ preventScroll: true }); // so that the keys work at once
    if (!this.job?.running) for (const id of ["rerun-text", "rules-text", "why-text"]) $(id).textContent = "";
    window.scrollTo(0, 0);
    const at = clip === null ? 0 : this.shots.findIndex((p) => p.clip === clip && p.i === i);
    this.choose(this.first, this.views.at(-1)!.run.id === "live" ? "" : this.views.at(-1)!.run.id);
    this.show(Math.max(0, at));
  }

  private async fetch(id: string): Promise<boolean> {
    try {
      const reply = await fetch(`/api/recordings/detail?id=${id}`), data = await reply.json() as Detail & { error?: string };
      if (this.current !== id) return false; // closed, or another one was opened meanwhile
      if (!reply.ok) throw new Error(data.error ?? "the simulator refused");
      const same = this.detail?.id === data.id && this.detail.clips.length === data.clips.length;
      if (!same) { this.images.clear(); this.whys.clear(); } // picture numbers moved
      this.detail = data;
    } catch (err) {
      if (this.current !== id) return false;
      this.problem(`This recording cannot be opened: ${err instanceof Error ? err.message : String(err)}.`);
      return false;
    }
    this.problem(null);
    this.shots = pictures(this.detail);
    this.views = this.detail.runs.map((r) => new RunView(r, this.shots));
    this.gaps = holes(this.shots);
    return true;
  }

  private async reload(): Promise<void> {
    if (this.detail === null || this.box.hidden) return;
    const t = this.playhead;
    if (!await this.fetch(this.detail.id)) return;
    const known = (id: string): boolean => this.views.some((v) => v.run.id === id);
    this.choose(known(this.first) ? this.first : "live", known(this.other) ? this.other : "");
    this.seek(t);
  }

  private problem(text: string | null): void {
    for (const id of ["player-problem", "recordings-problem"]) { // the second one is visible while the player is closed
      $(id).hidden = text === null || (id === "recordings-problem") !== this.box.hidden;
      $(id).textContent = text;
    }
  }

  private kept(): boolean {
    return this.detail?.clips.every((c) => c.keep) ?? false;
  }

  private view(id: string): RunView | undefined {
    return this.views.find((v) => v.run.id === id);
  }

  private choose(first: string, other: string): void {
    this.first = first;
    this.other = other === first ? "" : other;
    const view = this.view(first)!, d = this.detail!, frames = this.shots.length;
    this.events = events(view, d.clips.flatMap((c) => c.marks));
    this.log = log(view);
    const when = new Date(d.created * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    $("player-title").textContent = `${when}, ${clock(this.end())}${sourceName(d.source) ? `, ${sourceName(d.source)}` : ""}`;
    $("player-keep").textContent = this.kept() ? "Kept" : "Keep";
    $("player-keep").setAttribute("aria-pressed", String(this.kept()));
    const options = (chosen: string, except: string): HTMLOptionElement[] => this.views.filter((v) => v.run.id !== except)
      .map((v) => new Option(v.name, v.run.id, false, v.run.id === chosen));
    $("show-run").replaceChildren(...options(this.first, ""));
    $("other-run").replaceChildren(new Option("nothing", "", false, this.other === ""), ...options(this.other, this.first));

    const runs = this.views.map((v) => v.run);
    const heads = this.views.map((v) => {
      const more = [changes(v.run.changed, v.run.parrot), v.run.clips < d.clips.length ? `${v.run.clips} of ${d.clips.length} parts` : "",
        v.run.blind ? "brightness and other things were not recorded, so rules that need them did not act" : ""].filter(Boolean).join("; ");
      return `<th scope="col" data-hint="run-name" class="${v.run.id === this.first ? "first" : v.run.id === this.other ? "other" : ""}">${v.name}${more ? `<small>${more}</small>` : ""}
        <span class="row"><button type="button" data-show="${v.run.id}" data-hint="run-show" ${v.run.id === this.first ? "disabled" : ""}>Show</button>${v.run.id === "live" ? "" : `<button type="button" data-remove="${v.run.id}" data-hint="run-remove">Delete</button>`}</span></th>`;
    }).join("");
    $("runs").innerHTML = `<table><thead><tr><td></td>${heads}</tr></thead><tbody>${comparison(runs, frames)
      .map(([title, ...cells]) => `<tr><th scope="row" data-hint="row-${slug(title)}">${title}</th>${cells.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
    const second = this.view(this.other), list = second ? differences(view, second, this.shots) : [];
    const found = second?.run.model === view.run.model ? "counted" : "found"; // the same model: compare what the rules made of it
    $("differences").innerHTML = !second ? `<p class="hint">Choose a result under “Compare with” to see where two of them differ.</p>`
      : `<h3><span data-hint="differences">Where they differ most</span></h3>` + (list.length ? `<ul class="gaps">${list.slice(0, 12).map((x) =>
        `<li><button type="button" data-t="${x.t}">${exact(x.t)}</button> only ${x.only === "a" ? view.name : second.name} ${found} the cat, for ${x.seconds.toFixed(1)} s</li>`).join("")}</ul>`
        : `<p>Both ${found} the cat at the same moments, give or take 0.4 s.</p>`);
    const changed = ruleChanges(view), title = (id: string): string => this.parts.find((p) => p.id === id)?.title ?? id;
    const word = (s: string): string => (s === "present" ? "sure" : s === "unknown" ? "not counted" : s);
    $("rule-changes").innerHTML = changed.length === 0 ? "" : `<h3><span data-hint="rule-changes">What the rules changed in ${view.name}</span></h3><ul class="gaps">${changed.slice(0, 40).map((x) =>
      `<li><button type="button" data-t="${x.t}">${exact(x.t)}</button> ${word(x.before)} to ${word(x.after)}, ${x.pictures} ${x.pictures === 1 ? "picture" : "pictures"}: ${title(x.rule)}</li>`).join("")}</ul>`;
    $("player-log").replaceChildren(...this.log.map((x) => {
      const item = document.createElement("li"), jump = document.createElement("button");
      jump.type = "button";
      jump.dataset["t"] = String(x.t);
      jump.textContent = `${exact(Math.max(0, x.t))}  ${x.text}`;
      item.append(jump);
      return item;
    }));
    $("legend").innerHTML = `<span style="--c:${FIRST}">${view.name}</span>${second ? `<span style="--c:${OTHER}">${second.name}</span>` : ""}
      <span style="--c:${HELD}" data-hint="legend-held">Position held by the tracker</span><span style="--c:${LIKELY}" data-hint="legend-likely">Likely: counted because of a rule</span><span>Bar height is how sure the model is. A gap is a picture it did not analyse.</span>`;
    $("rules-of").textContent = `Judges what ${view.name} found again with other rules. No model runs, so it takes a moment. Choose another result under “Show” to start from that one.`;
    $("why-title").textContent = `Why ${view.name} missed the cat`;
    $("why-run").innerHTML = view.run.why ? runHtml(view.run.why) : `<p class="hint">Looks at every picture without a find, tries the misses again brighter, sharper, turned and closer, and counts the likely reasons. This can take a minute or two.</p>`;
    this.drawnMarkers = "";
    this.draw();
    this.describe(this.wanted);
    if (this.visible() && document.activeElement === document.body) $("whole").focus({ preventScroll: true }); // the button is gone
  }

  private async remove(id: string): Promise<void> {
    if (await this.post("/api/recordings/delete-run", { id: this.detail!.id, run: id }) !== null) await this.reload();
  }

  // ---- why the cat was missed

  private whyKey = (): string => `${this.first}:${this.wanted}`;

  private why(): void {
    const key = this.whyKey(), shot = this.shots[this.wanted];
    if (this.asked === key || !shot) {
      this.asked = null;
      return this.describe(this.wanted);
    }
    this.setPlaying(false);
    this.asked = key;
    this.describe(this.wanted);
    if (this.whys.has(key)) return;
    void this.post("/api/why", { clip: shot.clip, i: shot.i, run: this.first }).then((answer) => {
      if (answer !== null) this.whys.set(key, answer as unknown as PictureWhy);
      if (this.asked !== key) return;
      if (answer !== null) this.describe(this.wanted);
      else $("why-picture").textContent = `That did not work: ${$("problem").textContent}`;
    });
  }

  /** The open reasons belong to one picture; moving on closes them. */
  private showWhy(): void {
    const key = this.whyKey(), open = this.asked === key, answer = this.whys.get(key), panel = $("why-picture");
    if (!open) this.asked = null;
    $("why").setAttribute("aria-expanded", String(open));
    panel.hidden = !open;
    $("now").hidden = open;
    if (open) panel.innerHTML = answer ? pictureHtml(answer, whereLost(this.view(this.first)!, this.wanted), this.view(this.first)!.run.model) : `<p role="status">Asking the models about this picture. This takes a few seconds.</p>`;
  }

  // ---- moving

  private start = (): number => this.detail?.clips[0]?.start_s ?? 0;
  private end = (): number => { const c = this.detail?.clips.at(-1); return c ? c.start_s + c.duration_s : 0; };

  private seek(t: number): void {
    if (this.shots.length) this.show(nearest(this.shots, t, (p) => p.t));
  }

  private show(i: number): void {
    if (!this.shots.length) return;
    this.wanted = Math.min(this.shots.length - 1, Math.max(0, i));
    this.playhead = this.shots[this.wanted]!.t;
    this.draw();
    void this.loadWanted();
  }

  private go(what: string): void {
    const t = this.playhead, view = this.view(this.first)!;
    if (what === "play") return void this.toggle();
    this.setPlaying(false);
    if (what === "back") this.show(this.wanted - 1);
    if (what === "next") this.show(this.wanted + 1);
    if (what === "second-back") this.seek(t - 1);
    if (what === "second-next") this.seek(t + 1);
    if (what === "event-next") { const e = this.events.find((x) => this.place(x.t) > this.wanted); if (e) this.seek(e.t); }
    if (what === "event-back") { const e = this.events.filter((x) => this.place(x.t) < this.wanted).at(-1); if (e) this.seek(e.t); }
    if (what === "analysed-next") this.show(view.nextAnalysed(this.wanted, 1) ?? this.wanted);
    if (what === "analysed-back") this.show(view.nextAnalysed(this.wanted, -1) ?? this.wanted);
  }

  private place(t: number): number {
    return nearest(this.shots, t, (p) => p.t);
  }

  private key(e: KeyboardEvent): void {
    const el = e.target as HTMLElement;
    if (e.ctrlKey || e.altKey || e.metaKey || el.matches("select, input")) return;
    if (e.key === " " && el.matches("button, summary")) return; // Space presses the focused button
    const what = { ArrowLeft: e.shiftKey ? "second-back" : "back", ArrowRight: e.shiftKey ? "second-next" : "next", " ": "play",
      PageUp: "event-back", PageDown: "event-next", a: "analysed-back", s: "analysed-next" }[e.key];
    if (what) this.go(what);
    else if (e.key === "w") this.why();
    else if (e.key === "Escape") goTo("recordings");
    else if (e.key === "Home") this.show(0);
    else if (e.key === "End") this.show(this.shots.length - 1);
    else return;
    e.preventDefault();
  }

  private toggle(): void {
    if (!this.playing && this.wanted === this.shots.length - 1) this.show(0);
    this.setPlaying(!this.playing);
    if (!this.playing) return;
    this.clockAt = performance.now();
    requestAnimationFrame(() => this.run());
  }

  private setPlaying(on: boolean): void {
    this.playing = on;
    $("player-play").textContent = on ? "Pause" : "Play";
  }

  private run(): void {
    if (!this.playing) return;
    const now = performance.now();
    this.playhead += (now - this.clockAt) / 1000 * Number($<HTMLSelectElement>("speed").value);
    this.clockAt = now;
    const gap = this.gaps.find((g) => this.playhead > g.from && this.playhead < g.to);
    if (gap) this.playhead = gap.to; // nothing to see there
    const i = Math.max(0, lastAt(this.shots, this.playhead, (p) => p.t));
    if (i !== this.wanted) {
      this.wanted = i;
      void this.loadWanted();
    }
    this.draw();
    if (i === this.shots.length - 1) return this.setPlaying(false);
    requestAnimationFrame(() => this.run());
  }

  // ---- pictures

  private image(i: number): Promise<HTMLImageElement> {
    const known = this.images.get(i);
    this.images.delete(i); // to the young end
    const shot = this.shots[i]!;
    const image = known ?? (async () => {
      const img = new Image();
      img.alt = "";
      img.src = pictureUrl(shot.clip, shot.i);
      await img.decode();
      return img;
    })();
    this.images.set(i, image);
    if (!known) image.catch(() => { if (this.images.get(i) === image) this.images.delete(i); });
    while (this.images.size > CACHE) this.images.delete(this.images.keys().next().value!);
    return image;
  }

  /** One picture at a time, always the newest wish, so scrubbing shows what the link can carry. */
  private async loadWanted(): Promise<void> {
    if (this.loadingShot) return;
    this.loadingShot = true;
    try {
      for (let done = -1; done !== this.wanted;) {
        done = this.wanted;
        try {
          const img = await this.image(done);
          $("player-picture").querySelector("img")?.remove();
          $("player-picture").prepend(img);
          $("player-boxes").setAttribute("viewBox", `0 0 ${img.naturalWidth} ${img.naturalHeight}`);
          this.describe(done);
          this.problem(null);
        } catch {
          this.problem("This picture cannot be read. The part may have been deleted meanwhile.");
        }
      }
    } finally {
      this.loadingShot = false;
    }
    if (!this.box.hidden) for (let i = 1; i <= AHEAD && this.wanted + i < this.shots.length; i++) void this.image(this.wanted + i).catch(() => undefined);
  }

  /** Boxes and words for the picture on screen. */
  private describe(i: number): void {
    const shot = this.shots[i];
    if (!shot) return;
    $("picture-title").textContent = `Picture ${i + 1} of ${this.shots.length}, at ${shot.t.toFixed(2)} s`;
    $("picture-results").innerHTML = this.views.map((v) => {
      const at = v.at(i), r = at?.result, sure = r ? confidence(r) : null;
      const said = !r ? "" : r.found ? `cat, ${percent(sure ?? 0)} sure` : sure === null ? "no cat" : `unsure, ${percent(sure)}`;
      const cell = at === null ? "not analysed" : at.own ? `<b>${said}</b>` : `not analysed<small>${at.behind_s.toFixed(2)} s before: ${said}</small>`;
      const cat = !r || !counted(r) || r.distance_m === null ? "unknown" : `${r.status === "likely" ? "likely, " : ""}${r.distance_m.toFixed(2)} m away` +
        (r.closing_speed_mps !== null && Math.abs(r.closing_speed_mps) >= 0.05 ? `<small>${r.closing_speed_mps > 0 ? "coming" : "leaving"} at ${Math.abs(r.closing_speed_mps).toFixed(2)} m/s</small>` : "");
      const later = r ? confirmedLater(v, r) : null;
      const then = later === null ? "" : `<small>${later ? "the next picture confirmed it" : "the next picture did not confirm it"}</small>`;
      const tone = v.run.id === this.first ? "first" : v.run.id === this.other ? "other" : "";
      return `<tr class="${at?.own ? "" : "faded"}"><th scope="row" data-hint="col-result" class="${tone}">${v.name}</th><td data-hint="col-picture">${cell}</td><td data-hint="col-cat">${r?.status === "absent" ? "not there" : cat}${then}</td><td data-hint="col-took">${at?.own ? `${r!.ms} ms` : ""}</td></tr>`;
    }).join("");
    const shown = this.view(this.first)?.at(i), verdict = shown?.own ? shown.result.verdict : null;
    $("picture-trace").textContent = verdict ? traceText(verdict, this.parts) : "";
    const live = this.views[0]!, analysed = live.analysed(i);
    $("live-badge").textContent = analysed ? "Analysed live" : "Skipped live";
    $("live-badge").dataset["on"] = String(analysed);
    if (i === this.wanted) this.showWhy();
    const state = this.view(this.first)!.stateAt(shot.t);
    $("robot-now").textContent = state === null ? "Robot: play was off." : `Robot: ${state}.`;
    const top = sceneAt(this.view(this.first)!, i, shot.t);
    $("player-scene").toggleAttribute("hidden", top === null);
    if (top) $("player-scene").innerHTML = scene(top);
    const line = lastAt(this.log, shot.t + 0.05, (x) => x.t), list = $("player-log");
    [...list.children].forEach((el, n) => el.classList.toggle("on", n === line));
    const on = list.children[line] as HTMLElement | undefined;
    if (on && (on.offsetTop < list.scrollTop || on.offsetTop + on.offsetHeight > list.scrollTop + list.clientHeight)) list.scrollTop = on.offsetTop - list.clientHeight / 2;
    this.boxes(i);
  }

  private boxes(i: number): void {
    const [, , width, height] = $("player-boxes").getAttribute("viewBox")?.split(" ").map(Number) ?? [];
    if (!width || !height) return;
    const size = Math.max(width, height) / 38;
    const rect = (b: number[], kind: string, own: boolean, label: string, below: boolean): string => {
      const [x, y, w, h] = [b[0]! * width, b[1]! * height, b[2]! * width, b[3]! * height];
      const at = below ? Math.min(height - 4, y + h + size) : Math.max(size, y - 5);
      return `<g class="${kind}" opacity="${own ? 1 : 0.45}"><rect x="${x}" y="${y}" width="${w}" height="${h}"/>${label ? `<text x="${x + 3}" y="${at}" font-size="${size}">${label}</text>` : ""}</g>`;
    };
    const parts: string[] = [];
    for (const [id, kind] of [[this.other, "second"], [this.first, "shown"]] as const) {
      const at = this.view(id)?.at(i);
      if (!at) continue;
      if (kind === "shown" && at.result.target && !at.result.found) parts.push(rect(at.result.target, "held", at.own, "", false));
      for (const b of at.result.boxes) {
        const sure = b[4] ?? (at.result.boxes.length === 1 ? at.result.best : null);
        parts.push(rect(b, kind, at.own, `cat${sure === null ? "" : ` ${percent(sure)}`}${at.own ? "" : ", older"}`, kind === "second"));
      }
    }
    const why = i === this.wanted && this.asked === this.whyKey() ? this.whys.get(this.asked) : undefined;
    const faint = why?.models.find((m) => m.model === this.view(this.first)!.run.model);
    if (faint?.box && faint.confidence < FOUND) parts.push(rect(faint.box, "faint", true, `cat ${percent(faint.confidence)}, not enough`, true));
    $("player-boxes").innerHTML = parts.join("");
  }

  // ---- time lines

  private range(near: boolean): [number, number] {
    return near ? around(this.playhead, Number($<HTMLSelectElement>("zoom").value), this.start(), this.end()) : [this.start(), Math.max(this.end(), this.start() + 0.1)];
  }

  private scrubbing(canvas: HTMLCanvasElement, near: boolean): void {
    let held: [number, number] | null = null; // the strip must not move under the finger
    const time = (e: PointerEvent, [from, to]: [number, number]): number =>
      from + Math.min(1, Math.max(0, (e.offsetX - GUTTER) / (canvas.clientWidth - GUTTER))) * (to - from);
    canvas.addEventListener("pointerdown", (e) => {
      this.setPlaying(false);
      canvas.setPointerCapture(e.pointerId);
      held = this.range(near);
      if (near) this.frozen = held;
      this.seek(time(e, held));
    });
    canvas.addEventListener("pointermove", (e) => {
      const t = time(e, held ?? this.range(near));
      if (held) this.seek(t);
      const row = held || e.offsetX >= GUTTER ? null : this.rowHint(e.offsetY, near); // the names at the left explain themselves
      if (row) canvas.dataset["hint"] = row;
      else delete canvas.dataset["hint"];
      if (row) return this.tip(0, 0, null);
      this.tip(e.offsetX + canvas.offsetLeft, canvas.offsetTop, this.hint(this.place(t)));
    });
    const done = (): void => { held = this.frozen = null; this.draw(); };
    canvas.addEventListener("pointerup", done);
    canvas.addEventListener("pointercancel", done);
    canvas.addEventListener("pointerleave", () => this.tip(0, 0, null));
  }
  private frozen: [number, number] | null = null;

  private rowHint(y: number, near: boolean): string {
    const models = 18 + (this.view(this.other) ? 2 : 1) * ((near ? NEAR_ROW : WHOLE_ROW) + 6);
    return y < 18 ? "strip-analysed" : y < models ? "strip-model" : "strip-robot";
  }

  private hint(i: number): string {
    const shot = this.shots[i];
    if (!shot) return "";
    const words = [this.first, this.other].flatMap((id) => {
      const v = this.view(id), at = v?.at(i);
      if (!v) return [];
      return [`${v.name}: ${!at?.own ? "not analysed" : at.result.found ? `cat ${percent(at.result.best)}` : "no cat"}`];
    });
    const state = this.view(this.first)!.stateAt(shot.t);
    return [`${shot.t.toFixed(2)} s`, ...words, ...(state ? [`robot: ${state}`] : [])].join("\n");
  }

  private tip(x: number, y: number, text: string | null): void {
    const tip = $("tip");
    tip.hidden = !text;
    if (!text) return;
    tip.textContent = text;
    tip.style.left = `${Math.min(Math.max(0, x - tip.offsetWidth / 2), $("lines").clientWidth - tip.offsetWidth)}px`;
    tip.style.top = `${y - tip.offsetHeight - 6}px`;
  }

  private draw(): void {
    if (!this.visible() || this.detail === null || !this.shots.length) return;
    this.strip($<HTMLCanvasElement>("whole"), this.range(false), false);
    this.strip($<HTMLCanvasElement>("near"), this.frozen ?? this.range(true), true);
    this.markers();
    $("player-time").textContent = `${this.playhead.toFixed(2)} s of ${this.end().toFixed(2)} s`;
    const whole = $("whole");
    whole.setAttribute("aria-valuemin", "0");
    whole.setAttribute("aria-valuemax", this.end().toFixed(2));
    whole.setAttribute("aria-valuenow", this.playhead.toFixed(2));
  }

  private strip(canvas: HTMLCanvasElement, [from, to]: [number, number], near: boolean): void {
    const second = this.view(this.other), rows = second ? 2 : 1, tall = near ? NEAR_ROW : WHOLE_ROW;
    const width = canvas.clientWidth, height = 18 + rows * (tall + 6) + 14 + 18, scale = devicePixelRatio;
    if (canvas.width !== Math.round(width * scale) || canvas.height !== Math.round(height * scale)) {
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      canvas.style.height = `${height}px`;
    }
    const c = canvas.getContext("2d")!;
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, width, height);
    c.font = "12px system-ui, sans-serif";
    c.textBaseline = "middle";
    const x = (t: number): number => GUTTER + (t - from) / (to - from) * (width - GUTTER);
    const label = (text: string, y: number, colour?: string): void => {
      if (colour) { c.fillStyle = colour; c.fillRect(6, y - 5, 10, 10); }
      c.fillStyle = MUTED;
      c.fillText(text, colour ? 22 : 6, y);
    };
    const low = Math.max(0, lastAt(this.shots, from, (p) => p.t)), high = Math.min(this.shots.length - 1, lastAt(this.shots, to, (p) => p.t) + 1);

    // which pictures were analysed while recording
    label("analysed live", 8);
    const live = this.views[0]!;
    for (let i = low; i <= high; i++) {
      const at = x(this.shots[i]!.t);
      if (at < GUTTER || at > width) continue;
      c.fillStyle = live.analysed(i) ? "#fff" : LINE;
      if (near) c.fillRect(at - 2, live.analysed(i) ? 3 : 6, 4, live.analysed(i) ? 10 : 4);
      else if (live.analysed(i)) c.fillRect(at, 3, 1, 10);
    }
    let y = 18;
    for (const [view, colour] of [[this.view(this.first), FIRST], [second, OTHER]] as const) {
      if (!view) continue;
      label(modelName(view.run.model), y + tall / 2, colour);
      c.fillStyle = "#161922";
      c.fillRect(GUTTER, y, width - GUTTER, tall);
      const step = near ? Math.max(2, Math.min(12, (width - GUTTER) / Math.max(1, high - low) - 2)) : 1.2;
      for (let i = Math.max(0, lastAt(view.results, from, (r) => r.picture_t)); i < view.results.length && view.results[i]!.picture_t <= to; i++) {
        const r = view.results[i]!, at = x(r.picture_t);
        if (at < GUTTER) continue;
        c.fillStyle = r.found ? colour : "#6b7285";
        const h = r.found ? Math.max(3, r.best * tall) : Math.max(2, r.best * tall);
        c.fillRect(at - step / 2, y + tall - h, step, h);
        if (r.status === "likely") { c.fillStyle = LIKELY; c.fillRect(at - step / 2, y, step, 4); }
      }
      y += tall + 6;
    }
    label("robot", y + 7);
    for (const band of this.view(this.first)!.states) {
      if (band.to < from || band.from > to) continue;
      const a = Math.max(GUTTER, x(band.from)), b = Math.min(width, x(Math.min(band.to, to)));
      c.fillStyle = STATE_COLOURS[band.value] ?? "#666";
      c.fillRect(a, y, Math.max(1, b - a - (near ? 2 : 0)), 14);
      if (b - a > 60) {
        c.fillStyle = "#12141a";
        c.fillText(band.value, a + 5, y + 7.5);
      }
    }
    y += 14;
    c.fillStyle = "#0008";
    for (const g of this.gaps) if (g.to > from && g.from < to) c.fillRect(Math.max(GUTTER, x(g.from)), 0, Math.min(width, x(g.to)) - Math.max(GUTTER, x(g.from)), y);
    const every = [0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800].find((s) => (to - from) / s <= (width - GUTTER) / 60) ?? 3600;
    c.fillStyle = MUTED;
    for (let k = Math.ceil(from / every - 1e-6); k * every <= to + 1e-6; k++) {
      const at = x(k * every), text = every < 1 ? exact(k * every) : clock(k * every);
      c.fillRect(at, y, 1, 4);
      c.fillText(text, Math.min(at, width - c.measureText(text).width - 1), y + 11);
    }
    if (near) for (const e of this.events) if (e.t >= from && e.t <= to) { c.fillStyle = "#ffffff55"; c.fillRect(x(e.t), 0, 1, y); }
    if (!near) { // where the strip below is
      const [a, b] = this.frozen ?? this.range(true);
      c.strokeStyle = "#ffffff88";
      c.strokeRect(x(a) + 0.5, 0.5, x(b) - x(a) - 1, y - 1);
    }
    c.fillStyle = "#fff";
    c.fillRect(x(this.playhead) - 1, 0, 2, y);
  }

  private drawnMarkers = "";
  private markers(): void {
    const row = $("event-row"), width = row.clientWidth, [from, to] = this.range(false);
    const key = `${this.detail!.id} ${this.first} ${width} ${this.events.length}`;
    if (key === this.drawnMarkers) return;
    this.drawnMarkers = key;
    const groups: { x: number; list: PlayerEvent[] }[] = []; // events too close to tap share one button
    for (const e of this.events) {
      const x = GUTTER + Math.min(1, Math.max(0, (e.t - from) / (to - from))) * (width - GUTTER), last = groups.at(-1);
      if (last && x - last.x < 24) last.list.push(e);
      else groups.push({ x, list: [e] });
    }
    row.replaceChildren(...groups.map(({ x, list }) => {
      const button = document.createElement("button");
      const text = list.slice(0, 12).map((e) => `${exact(Math.max(0, e.t))}  ${e.title}`).join("\n") + (list.length > 12 ? `\nand ${list.length - 12} more` : "");
      button.type = "button";
      button.dataset["t"] = String(list[0]!.t);
      const main = list.find((e) => e.kind === "mark") ?? list.find((e) => e.kind === "stop") ?? list[0]!;
      button.dataset["kind"] = main.kind;
      button.textContent = list.length > 1 ? String(list.length) : EVENT_SIGNS[main.kind];
      button.setAttribute("aria-label", list.length > 1 ? `${list.length} events: ${text}` : text);
      button.style.left = `${x}px`;
      const show = (): void => this.tip(x, row.offsetTop, text);
      button.addEventListener("pointerenter", show);
      button.addEventListener("focus", show);
      button.addEventListener("pointerleave", () => this.tip(0, 0, null));
      button.addEventListener("blur", () => this.tip(0, 0, null));
      return button;
    }));
  }

  // ---- reruns

  render(s: SimState): void {
    const before = this.job;
    this.job = s.rerun;
    // judging again can begin and end between two states, so the number tells too
    const ended = before !== undefined && s.rerun !== null && !s.rerun.running && (before === null || before.running || before.n !== s.rerun.n);
    if (ended && s.rerun && this.box.hidden && s.rerun.error !== null && s.rerun.error !== "cancelled") {
      this.problem(`${s.rerun.why ? "Finding reasons for" : "Running"} ${modelName(s.rerun.model)}${s.rerun.why ? "" : " again"} failed: ${s.rerun.error}.`);
    }
    if (this.box.hidden) return;
    const models = s.detectors.map((d) => `<option value="${d.name}" ${d.problem ? "disabled" : ""}>${modelName(d.name)}${d.problem ? ", not installed" : ""}</option>`).join("");
    const select = $<HTMLSelectElement>("rerun-model");
    if (select.dataset["options"] !== models) {
      select.innerHTML = models;
      select.dataset["options"] = models;
      const fresh = s.detectors.find((d) => !d.problem && !this.views.some((v) => v.run.model === d.name));
      if (fresh) select.value = fresh.name;
    }
    const job = s.rerun, here = job?.id === this.detail?.id;
    const doing = job === null ? null : job.why ? "why" : job.reuse ? "rules" : "rerun";
    for (const [part, idle] of [["rerun", "Run"], ["rules", "Judge again"], ["why", "Find reasons"]] as const) {
      const own = doing === part, busy = job?.running ?? false;
      $(`${part}-go`).textContent = busy && own ? "Cancel" : idle;
      $<HTMLButtonElement>(`${part}-go`).disabled = busy && !own;
      $(`${part}-progress`).hidden = !(busy && own);
      if (!job || !own) continue;
      if (busy) {
        $<HTMLProgressElement>(`${part}-progress`).value = job.progress;
        $(`${part}-text`).textContent = `${modelName(job.model)}, ${Math.round(job.progress * 100)}%${here ? "" : ", for another recording"}. Live recognition is slower meanwhile.`;
      } else if (ended) {
        $(`${part}-text`).textContent = job.error === null ? `${modelName(job.model)} is done and saved.` : job.error === "cancelled" ? "Cancelled." : `It failed: ${job.error}`;
        if (here && job.run !== null) {
          const done = job.run;
          void this.reload().then(() => { if (part !== "why" && this.view(done)) this.choose(this.first === done ? "live" : this.first, done); });
        }
      }
    }
  }
}
