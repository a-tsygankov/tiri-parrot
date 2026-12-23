// Popup hints. Anything with a data-hint attribute gets one: with the mouse after a short rest, with the Tab key,
// and on a touch screen by a tap (words) or a long press (controls). The words are in hints-text.ts.
import { choiceTexts, hintText, startLanguage, type Language } from "./hints-text.js";

const REST_MS = 600, NEXT_MS = 150, LEAVE_MS = 150, PRESS_MS = 550;
const TALL = 90; // beside something taller the hint sits at the pointer
const STORED = "tiri-sim-hints";
const CONTROL = "button, a, input, select, summary, label, canvas";

const stored = (): string | null => { try { return localStorage.getItem(STORED); } catch { return null; } };

export function watchHints(choice: HTMLSelectElement): void {
  let language: Language | "off" = startLanguage(stored(), navigator.language);
  const box = document.createElement("div");
  box.id = "hint";
  box.setAttribute("role", "tooltip");
  box.hidden = true;
  document.body.append(box);

  let anchor: Element | null = null, key = ""; // what the pointer or the keyboard is on, shown or not
  let described: Element | null = null; // the focused control that points to the hint
  let timer = 0, viaKeyboard = false, swallowClick = false;
  let mouse = false; // is there one on the page?
  const point = { x: 0, y: 0 };

  function fill(el: Element): boolean {
    const text = language === "off" ? null : hintText(key, language);
    if (text === null || language === "off") return false;
    const main = document.createElement("p");
    main.textContent = text;
    box.replaceChildren(main);
    box.lang = language;
    const select = el instanceof HTMLSelectElement ? el : el.querySelector("select");
    if (select) {
      const options = [...select.options];
      for (const c of choiceTexts(key, options.map((o) => o.value), select.value, language)) {
        const line = document.createElement("p"), name = document.createElement("b");
        name.textContent = `${options.find((o) => o.value === c.value)!.text}: `;
        name.lang = "en";
        line.className = c.chosen ? "chosen" : "";
        line.append(name, c.text);
        box.append(line);
      }
    }
    return true;
  }

  function place(el: Element, byPointer: boolean): void {
    const r = el.getBoundingClientRect(), atPointer = byPointer && r.height > TALL;
    const [left, top, bottom] = atPointer ? [point.x + 12, point.y - 6, point.y + 14] : [r.left, r.top, r.bottom];
    const width = box.offsetWidth, height = box.offsetHeight, gap = 6;
    const fitsBelow = bottom + gap + height <= innerHeight - 4;
    box.style.left = `${Math.max(8, Math.min(left, document.documentElement.clientWidth - width - 8))}px`;
    box.style.top = `${Math.max(4, fitsBelow || top - gap - height < 4 ? Math.min(bottom + gap, innerHeight - height - 4) : top - gap - height)}px`;
  }

  function show(byPointer: boolean): void {
    // the page redraws some parts ten times a second; take what is there now
    if (anchor && !anchor.isConnected) anchor = document.elementFromPoint(point.x, point.y)?.closest(`[data-hint="${key}"]`) ?? null;
    if (!anchor || !fill(anchor)) return;
    box.hidden = false;
    place(anchor, byPointer);
  }

  function hide(): void {
    window.clearTimeout(timer);
    box.hidden = true;
    described?.removeAttribute("aria-describedby");
    described = null;
  }

  function forget(): void {
    hide();
    anchor = null;
    key = "";
  }

  const later = (work: () => void, ms: number): void => {
    window.clearTimeout(timer);
    timer = window.setTimeout(work, ms);
  };
  const hinted = (target: EventTarget | null): HTMLElement | null => (target instanceof Element ? target.closest<HTMLElement>("[data-hint]") : null);

  document.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    mouse = true;
    point.x = e.clientX;
    point.y = e.clientY;
    if (e.target instanceof Node && box.contains(e.target)) return window.clearTimeout(timer); // the hint can be read and copied
    const el = hinted(e.target), next = el?.dataset["hint"] ?? "";
    if (next === key && (el === anchor || anchor?.isConnected === false)) {
      if (el !== null) {
        anchor = el;
        if (!box.hidden) window.clearTimeout(timer); // came back in time
      }
      return;
    }
    if (described !== null) hide(); // from the keyboard to the mouse
    const open = !box.hidden;
    anchor = el;
    key = next;
    if (el === null) later(hide, LEAVE_MS);
    else later(() => { hide(); show(true); }, open ? NEXT_MS : REST_MS);
  });
  document.documentElement.addEventListener("pointerleave", () => { mouse = false; forget(); });
  window.addEventListener("blur", forget);
  window.addEventListener("scroll", () => {
    if (described !== null) { // the Tab key itself scrolls to a control
      if (!box.hidden && anchor) place(anchor, false);
      return;
    }
    forget();
    if (!mouse) return;
    later(() => { // the page has come to rest under a mouse that did not move
      anchor = hinted(document.elementFromPoint(point.x, point.y));
      key = anchor?.getAttribute("data-hint") ?? "";
      show(true);
    }, REST_MS);
  }, { passive: true });
  window.addEventListener("resize", hide);

  document.addEventListener("keydown", (e) => {
    viaKeyboard = e.key === "Tab";
    if (e.key === "Escape" && !box.hidden) {
      e.stopImmediatePropagation(); // Esc closes the hint first, and only then the player
      e.preventDefault();
    }
    if (e.key !== "Shift") hide();
  }, true);
  document.addEventListener("focusin", (e) => {
    if (!viaKeyboard) return; // the page moves the focus itself too
    const target = e.target as HTMLElement, el = target.dataset["hintFocus"] ? target : hinted(target);
    forget();
    if (el === null) return;
    anchor = el;
    key = target.dataset["hintFocus"] ?? el.dataset["hint"]!;
    if (!fill(el)) return;
    target.setAttribute("aria-describedby", box.id); // read out at once, shown a little later
    described = target;
    timer = window.setTimeout(() => show(false), REST_MS);
  });
  document.addEventListener("focusout", () => { if (described !== null) forget(); });

  // ---- touch, and pressing anything
  let pressed: { x: number; y: number } | null = null;
  document.addEventListener("pointerdown", (e) => {
    swallowClick = false;
    if (e.target instanceof Node && box.contains(e.target)) return;
    viaKeyboard = false;
    hide(); // stays away until the pointer has been elsewhere
    mouse = e.pointerType !== "touch";
    if (mouse) return;
    const el = hinted(e.target);
    anchor = el;
    key = el?.dataset["hint"] ?? "";
    if (el === null) return;
    [point.x, point.y] = [e.clientX, e.clientY];
    pressed = { x: e.clientX, y: e.clientY };
    if ((e.target as Element).closest(CONTROL)) later(() => { show(true); swallowClick = !box.hidden; }, PRESS_MS);
  }, true);
  const lifted = (e: PointerEvent): void => {
    if (e.pointerType !== "touch" || pressed === null) return;
    const control = (e.target as Element).closest(CONTROL);
    pressed = null;
    if (control) { if (box.hidden) hide(); }
    else if (e.type === "pointerup") show(true);
  };
  document.addEventListener("pointerup", lifted, true);
  document.addEventListener("pointercancel", lifted, true);
  document.addEventListener("contextmenu", (e) => { if (pressed !== null && hinted(e.target)) e.preventDefault(); });
  document.addEventListener("click", (e) => {
    if (!swallowClick) return;
    swallowClick = false; // the long press asked for the hint, not for the action
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);

  // ---- the choice on the Settings page
  const mark = (): void => { document.body.classList.toggle("no-hints", language === "off"); };
  choice.value = language;
  mark();
  choice.addEventListener("change", () => {
    language = choice.value as Language | "off";
    try { localStorage.setItem(STORED, language); } catch { /* private mode: until the page is closed */ }
    forget();
    mark();
  });
}
