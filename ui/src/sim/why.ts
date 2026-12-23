// Words for "Why?": what a model gave away about a missed cat. No page access here, so node can test it.
import type { RunView } from "./player-model.js";
import { exact, modelName, percent } from "./recordings-text.js";
import type { Cause, ModelWhy, PictureWhy, RunWhy } from "./types.js";

export const FOUND = 0.4, WEAK = 0.2; // as TrackingEstimator: starts a cat, keeps one going

const CAUSES: Record<Cause, string> = {
  parrot: "the Parrot camera's poorer picture", dark: "too dark", small: "the cat is very small", edge: "cut off at the edge",
  brighter: "poor light", sharper: "blurred", turned: "unusual angle", closer: "cat too small or too much around it",
  confused: "taken for something else", "close-call": "just under the limit", unclear: "no clear reason",
};
const TRIES: Record<string, string> = { parrot: "without the Parrot camera", brighter: "brighter", sharper: "sharper", turned: "turned", closer: "closer" };

export const causeText = (cause: Cause): string => CAUSES[cause];
const text = (s: string): string => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

/** Whether the model, the tracker or the play logic let the cat go in this picture of a run. */
export function whereLost(view: RunView, picture: number): string {
  const at = view.at(picture), needs = view.run.min_confidence;
  if (!at?.own) return "This run did not look at this picture. The model was still busy with an earlier one, or the picture never arrived.";
  const r = at.result, cut = r.boxes.some((b) => b[0]! <= 0.01 || b[1]! <= 0.01 || b[0]! + b[2]! >= 0.99 || b[1]! + b[3]! >= 0.99);
  if (r.found) {
    if (r.status === "present") return "Nothing was lost: the model found a cat, and play could use it.";
    if (r.verdict?.waits) return "Nothing was lost: the cat is a new find, so a recognition rule waits for the next picture before the robot may move.";
    if (r.status === "likely") return "Nothing was lost: a recognition rule let this weak find count as likely the cat. The robot then stands still.";
    if (r.verdict?.blocked) return "The model found a cat, but a recognition rule did not let it count.";
    if (r.confidence < needs) {
      return `The model found a cat, but play did not use it: tracking was ${percent(r.confidence)} sure, and play needs ${percent(needs)}.` +
        (cut ? " Tracking trusts a cat less when it is cut off at the edge." : "");
    }
    return "The model found a cat, but its distance could not be worked out, so play did not use it.";
  }
  if (r.status === "likely") return `The model was only ${percent(r.best)} sure, but a recognition rule let it count as likely the cat.`;
  const held = r.target ? " Tracking still held the cat from earlier pictures." : "";
  if (r.best >= WEAK) return `The model was only ${percent(r.best)} sure. A new cat needs ${percent(FOUND)}.${held || " Tracking had no cat that this one could belong to."}`;
  return `The model itself saw no cat.${held || " Tracking and play had nothing to work with."}`;
}

function modelPart(m: ModelWhy, doubtful: boolean): string {
  const name = `<h4>${modelName(m.model)}</h4>`;
  if (m.problem !== undefined) return `<li>${name}<p>${text(m.problem)}</p></li>`;
  if (m.cause === null) return `<li>${name}<p>Finds the cat here, ${percent(m.confidence)} sure.</p></li>`;
  const instead = m.others.filter((o) => o.instead), rest = m.others.filter((o) => !o.instead).slice(0, 3);
  const named = (list: ModelWhy["others"]): string => list.map((o) => `${text(o.label)} ${percent(o.confidence)}`).join(", ");
  const lines = [
    `Likely reason: <b data-hint="cause-${m.cause}">${doubtful && m.cause === "unclear" ? "perhaps there is no cat in this picture" : causeText(m.cause)}</b>`,
    m.confidence > 0 ? `Cat ${percent(m.confidence)} sure, needs ${percent(FOUND)}` : "Not even a faint cat",
    instead.length ? `In its place it saw: ${named(instead)}` : "",
    rest.length ? `Elsewhere it saw: ${named(rest)}` : "",
    `Tried again: ${m.tries.map((t) => `<span class="${t.confidence >= FOUND ? "helped" : ""}">${TRIES[t.name] ?? text(t.name)} ${t.confidence > 0 ? percent(t.confidence) : "nothing"}</span>`).join(", ")}`,
  ];
  return `<li>${name}${lines.filter(Boolean).map((x) => `<p>${x}</p>`).join("")}</li>`;
}

export function pictureHtml(why: PictureWhy, lost: string, first = ""): string {
  const models = [...why.models].sort((a, b) => Number(b.model === first) - Number(a.model === first)); // the result shown comes first
  const where = why.cat === null ? "Nothing shows for sure that there is a cat in this picture."
    : why.cat.by === "nearby" ? "A picture close in time shows a cat. It may not be in this one." : `The place of the cat comes from ${modelName(why.cat.by)}.`;
  return `<p><b>In the result shown:</b> ${lost}</p><p>${where}${why.parrot ? " The models looked at the Parrot camera's version, made again, so numbers can differ a little from the recording." : ""}</p>
    <ul>${models.map((m) => modelPart(m, why.cat === null || why.cat.by === "nearby")).join("")}</ul>`;
}

const many = (n: number, one: string): string => `${n} ${n === 1 ? one : `${one}s`}`;

export function runHtml(why: RunWhy): string {
  if (!why.not_found) return "<p>It found the cat in every picture it analysed.</p>";
  const others = why.not_found - why.missed;
  const head = why.missed ? `Missed the cat in ${many(why.missed, "picture")}.${why.explained < why.missed ? ` Reasons for ${why.explained} of them, spread over the recording:` : ""}` : "No missed cat found.";
  const rows = why.causes.map((c) => `<li><b>${c.count}</b> <span data-hint="cause-${c.cause}">${causeText(c.cause)}</span>${c.cause === "confused" && c.instead.length ? ` (${c.instead.map(text).join(", ")})` : ""}
    <span class="row">${c.times.map((t) => `<button type="button" data-t="${t}">${exact(t)}</button>`).join("")}</span></li>`).join("");
  return `<p>${head}</p>${rows ? `<ul class="gaps">${rows}</ul>` : ""}${others ? `<p class="hint">In ${many(others, "other picture")} without a result nothing showed a cat${
    why.looked ? ". RT-DETR looked for one in the original pictures" : ""}. A cat that no model noticed is not counted.</p>` : ""}`;
}
