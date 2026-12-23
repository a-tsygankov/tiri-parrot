// The recognition rules on the Recognition tab: switch them, tune them, save and load whole sets.
// Titles, numbers and ranges come from the simulator (tiri_parrot/recognition.py), so a new rule needs no change here, only its hints in hints-text.ts.
import { verdictText } from "./explain.js";
import { active, setName, setOptions } from "./rule-sets.js";
import type { RuleSets, SimState } from "./types.js";

type Post = (path: string, body: object) => Promise<Record<string, unknown> | null>;
const HOLD_MS = 700; // a control just changed here; the simulator's next states may be older

export class RulesPanel {
  private sets: RuleSets | null = null;
  private loading = false;
  private state: SimState | null = null;
  private readonly touched = new Map<Element, number>();
  private readonly box: HTMLElement;
  private chosen = ""; // the set picked last; it stays named while it is being changed

  constructor(private readonly post: Post, private readonly changed: (sets: RuleSets) => void = () => undefined) {
    this.box = document.getElementById("recognition-rules")!;
    this.box.innerHTML = `
      <h2>When does a cat count?</h2>
      <p class="hint">Without rules the model and the tracking must be 60 % sure. A rule changes that limit for one picture. If a cat counts only because of a rule,
        the page says “likely”: the game goes on, but the robot stands still until it is sure again, for 5 s at most.</p>
      <p id="rule-verdict" data-hint="rule-verdict" class="rule-verdict"></p>
      <div class="row">
        <label data-hint="rule-set">Rule set <select id="rule-set"></select></label>
        <span id="rule-set-changed" role="status"></span>
        <button type="button" id="rule-set-delete" data-hint="rule-set-delete" hidden>Delete</button>
      </div>
      <form class="row" id="rule-set-save">
        <label data-hint="rule-set-name">Save as <input type="text" id="rule-set-name" maxlength="40" autocomplete="off"></label>
        <button type="submit" data-hint="rule-set-save">Save</button><span id="rule-set-note" role="status"></span>
      </form>
      <ul id="rule-list" class="rule-list"></ul>`;
    this.box.hidden = false;
    this.find("rule-set").addEventListener("change", () => void this.load());
    this.find("rule-set-delete").addEventListener("click", () => void this.remove());
    this.find("rule-set-save").addEventListener("submit", (e) => {
      e.preventDefault();
      void this.save();
    });
    this.find("rule-list").addEventListener("change", (e) => {
      const el = e.target as HTMLInputElement, value = el.type === "checkbox" ? el.checked : el.valueAsNumber;
      if (typeof value === "number" && Number.isNaN(value)) return;
      this.touched.set(el, performance.now() + HOLD_MS);
      void this.post("/api/settings", { [el.name]: value });
    });
    void this.fetch();
  }

  private find<T extends HTMLElement = HTMLElement>(id: string): T {
    return this.box.querySelector<T>(`#${id}`)!;
  }

  private async fetch(): Promise<void> {
    if (this.loading) return;
    this.loading = true;
    try {
      const reply = await fetch("/api/rules");
      if (reply.ok) this.use(await reply.json() as RuleSets);
    } catch {
      window.setTimeout(() => void this.fetch(), 2000); // the page already says that the simulator is not running
    } finally {
      this.loading = false;
    }
  }

  private use(sets: RuleSets): void {
    this.sets = sets;
    this.changed(sets);
    this.find("rule-list").replaceChildren(...sets.parts.map((part) => {
      const item = document.createElement("li"), label = document.createElement("label"), box = document.createElement("input");
      const title = document.createElement("b"), detail = document.createElement("p"), numbers = document.createElement("div");
      item.dataset["rule"] = part.id;
      label.className = "switch";
      label.dataset["hint"] = part.switch; // a new rule without a hint simply has none
      Object.assign(box, { type: "checkbox", name: part.switch });
      title.textContent = part.title;
      label.append(box, title);
      detail.textContent = part.detail;
      numbers.className = "fields";
      for (const n of part.numbers) {
        const field = document.createElement("label"), input = document.createElement("input");
        field.dataset["hint"] = n.name;
        Object.assign(input, { type: "number", name: n.name, min: String(n.low), max: String(n.high), step: String(n.step) });
        field.append(`${n.label} `, input);
        numbers.append(field);
      }
      item.append(label, detail, numbers);
      return item;
    }));
    if (this.state) this.render(this.state);
  }

  private async load(): Promise<void> {
    const name = this.find<HTMLSelectElement>("rule-set").value;
    this.chosen = name;
    this.touched.clear();
    if (name) await this.post("/api/rules/load", { name });
  }

  private async save(): Promise<void> {
    const input = this.find<HTMLInputElement>("rule-set-name"), name = input.value.trim(), note = this.find("rule-set-note");
    const answer = await this.post("/api/rules/save", { name });
    note.textContent = answer === null ? document.getElementById("problem")!.textContent : `Saved as ${name}`;
    if (answer === null) return;
    this.chosen = name;
    input.value = "";
    this.use(answer as unknown as RuleSets);
  }

  private async remove(): Promise<void> {
    const name = this.chosen, answer = await this.post("/api/rules/delete", { name });
    if (answer === null) return;
    this.chosen = "";
    this.find("rule-set-note").textContent = `Deleted ${name}. Its settings stay in use until you choose others.`;
    this.use(answer as unknown as RuleSets);
  }

  render(s: SimState): void {
    this.state = s;
    if (this.sets === null) return;
    const values = s.settings as unknown as Record<string, string | number | boolean>;
    for (const el of this.box.querySelectorAll<HTMLInputElement>("#rule-list input")) {
      if ((this.touched.get(el) ?? 0) > performance.now()) continue;
      if (el.type === "checkbox") el.checked = values[el.name] === true;
      else if (el !== document.activeElement) el.value = String(values[el.name]);
    }
    const decided = s.verdict?.accepted ?? s.verdict?.blocked ?? s.verdict?.waits ?? null;
    for (const el of this.box.querySelectorAll<HTMLElement>("[data-rule]")) {
      const part = this.sets.parts.find((p) => p.id === el.dataset["rule"])!;
      el.classList.toggle("on", part.id === decided);
      el.classList.toggle("off", values[part.switch] !== true);
    }
    const text = verdictText(s.verdict, this.sets.parts, s.limits.min_confidence), line = this.find("rule-verdict");
    if (line.textContent !== text) line.textContent = text;

    const same = setName(this.sets, values), list = this.find<HTMLSelectElement>("rule-set");
    if (same !== null) this.chosen = same === this.chosen || !(this.chosen in active(this.sets, values)) ? same : this.chosen;
    const options = setOptions(this.sets, this.chosen);
    if (list.dataset["options"] !== options) {
      list.innerHTML = options;
      list.dataset["options"] = options;
    }
    if (document.activeElement !== list) list.value = this.chosen;
    this.find("rule-set-changed").textContent = same === null ? (this.chosen ? "changed, not saved" : "not saved") : "";
    this.find("rule-set-delete").hidden = !(this.chosen in this.sets.saved);
  }
}
