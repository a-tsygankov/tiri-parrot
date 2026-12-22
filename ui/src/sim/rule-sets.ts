// Named rule sets: which one is in use, and the choices for a select. No page access here, so node can test it.
import type { RuleSets } from "./types.js";

type Values = Record<string, string | number | boolean>;
const text = (s: string): string => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

/** Sets that do the same as `values`. Numbers of rules that are off do not matter. */
export function active(sets: RuleSets, values: Values): Record<string, true> {
  const same = (known: Values): boolean => sets.parts.every((p) => known[p.switch] === values[p.switch]
    && (known[p.switch] !== true || p.numbers.every((n) => known[n.name] === values[n.name])));
  return Object.fromEntries(Object.entries({ ...sets.presets, ...sets.saved }).filter(([, known]) => same(known)).map(([name]) => [name, true]));
}

export function setName(sets: RuleSets, values: Values): string | null {
  return Object.keys(active(sets, values))[0] ?? null;
}

/** Options of a select, built-in sets first. `chosen` "" adds an entry for settings without a name. */
export function setOptions(sets: RuleSets, chosen: string): string {
  const option = (name: string): string => `<option value="${text(name)}">${text(name)}</option>`;
  const saved = Object.keys(sets.saved);
  return (chosen === "" ? `<option value="">Own settings</option>` : "")
    + `<optgroup label="Built in">${Object.keys(sets.presets).map(option).join("")}</optgroup>`
    + (saved.length ? `<optgroup label="Saved by you">${saved.map(option).join("")}</optgroup>` : "");
}
