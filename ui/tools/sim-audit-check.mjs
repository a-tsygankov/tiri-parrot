// Automated part of the shared ui-audit / ui-testing checks for the live simulator's pages.
//
//   cd ui && npm ci && npm run build && node tools/sim-audit-check.mjs [outDir]
//
// Needs Chromium (Playwright) and the packages of requirements-sim.txt; set PYTHON to
// choose the interpreter, and SIZES (for example SIZES=375,desktop) to check only some sizes. Starts the real simulator in a temporary folder with a drawn
// recording, then opens every page, the player and the iPhone page at phone and desktop
// sizes. Checks with axe-core (WCAG 2 A and AA rules), no sideways scrolling, the popup
// hints, and the player's keyboard control. Saves screenshots. It cannot prove accessibility, and
// emulated Chromium is not Safari on an iPhone.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const REPO = fileURLToPath(new URL("../..", import.meta.url));
const OUT = process.argv[2] ?? join(tmpdir(), "tiri-sim-audit");
mkdirSync(OUT, { recursive: true });
const data = mkdtempSync(join(tmpdir(), "tiri-sim-audit-data-"));

const FIXTURE = `
import sys, threading
from pathlib import Path
from tiri_parrot import live_sim
from tiri_parrot.arstream import Frame
from tiri_parrot.sim_recordings import Library, Recorder
from tiri_parrot.synthetic import render_scene
folder = Path(sys.argv[1])
sim = live_sim.LiveSim(data_dir=folder, status=lambda name: "not needed for this check")
recorder = Recorder(Library(folder / "recordings", owner=True), sim.settings, auto=True, source="phone")
jpeg = render_scene(64, 48, None)
for i in range(120):
    t = i / 10
    recorder.frame(Frame(jpeg, t, i, None, 64, 48))
    found = 20 < i < 90
    if i % 3 == 0:
        recorder.trace("result", t + 0.2, dict(picture_t=t, ms=200, found=found, best=0.9 if found else 0.0,
            boxes=[[0.4, 0.4, 0.2, 0.3, 0.9]] if found else [], target=None, status="present" if found else "unknown", confidence=0.9,
            distance_m=2.0 if found else None, closing_speed_mps=0.1, bearing_deg=5.0, offset_m=0.3, tracks=1))
    if i == 30:
        recorder.trace("decision", t, dict(state="retreat", stop_cause=None, reason="burst"))
        recorder.trace("log", t, dict(event="state", text="retreat: burst"))
    if i == 60:
        recorder.trace("decision", t, dict(state="caught", stop_cause="catch-envelope", reason="cat-close"))
        recorder.trace("log", t, dict(event="state", text="caught: catch-envelope"))
    recorder.flush()
recorder.stop()
phone = live_sim.make_phone_server(0, sim, folder, addresses=["127.0.0.1"], host="127.0.0.1")
server = live_sim.LocalServer(0, sim, phone)
threading.Thread(target=phone.serve_forever, daemon=True).start()
print(f"http://127.0.0.1:{server.server_address[1]}/ {phone.links[0]}", flush=True)
server.serve_forever()
`;
const python = process.env.PYTHON ?? "python3";
const server = spawn(python, ["-c", FIXTURE, data], { cwd: REPO, stdio: ["ignore", "pipe", "inherit"] });
const [laptop, phone] = await new Promise((resolve, reject) => {
  server.stdout.once("data", (line) => resolve(String(line).trim().split(" ")));
  server.once("exit", (code) => reject(new Error(`the simulator ended with ${code}`)));
});

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` (${detail})` : ""}`);
  if (!ok) failures += 1;
}

async function audit(page, name) {
  const found = await page.evaluate(async (source) => {
    if (!window.axe) (0, eval)(source);
    const result = await window.axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] });
    return result.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 4).map((n) => n.target.join(" ")).join(", ")}`);
  }, axe);
  check(`${name}: axe-core`, found.length === 0, found.join("; "));
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  check(`${name}: no sideways scrolling`, wide <= 0, `${wide} px`);
  await page.screenshot({ path: join(OUT, `${name}.png`) });
}

/** Controls on screen that explain themselves nowhere. Times to jump to and event signs say what they do. */
const unexplained = (page) => page.evaluate(() => [...document.querySelectorAll("header :is(button, a), main :is(button, select, input, a, summary, th)")]
  .filter((el) => el.checkVisibility() && !el.matches("[data-t], .hint a") && !el.closest("[data-hint]"))
  .map((el) => el.id || el.textContent.trim().slice(0, 30)));

/** Popup hints with the mouse, the keyboard and a finger, in both languages. */
async function hints(page, label) {
  const hint = page.locator("#hint"), away = async () => { await page.mouse.move(2, 2); await hint.waitFor({ state: "hidden" }); };
  const inside = () => hint.evaluate((el) => { const r = el.getBoundingClientRect(); return r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; });
  await page.click('#tabs [data-tab="settings"]');
  await page.locator('[data-setting="mode"]').hover();
  await hint.waitFor();
  const lines = await hint.locator("p").count();
  check(`hints-${label}: the choices of a list`, lines === 5 && await hint.locator(".chosen").count() === 1, `${lines} lines`);
  check(`hints-${label}: inside the window`, await inside());
  await audit(page, `hint-${label}`);
  await hint.hover();
  await page.waitForTimeout(400);
  check(`hints-${label}: stays while it is read`, await hint.isVisible());
  await page.keyboard.press("Escape");
  check(`hints-${label}: Esc closes it`, await hint.isHidden());
  await away();
  await page.focus('[data-setting="mode"]');
  await page.keyboard.press("Tab");
  await hint.waitFor();
  check(`hints-${label}: with the Tab key`, await page.evaluate(() => document.activeElement.getAttribute("aria-describedby") === "hint"));
  await page.keyboard.press("Tab");
  await page.selectOption("#hint-language", "ru");
  await page.click('#tabs [data-tab="recognition"]');
  await page.waitForSelector("#rule-list li");
  for (const target of ["[name=rule_just_seen]", "#rule-set", "[data-setting=detector]"]) {
    await away();
    await page.locator(target).hover();
    await hint.waitFor();
    check(`hints-${label}: Russian, ${target}`, /[а-я]/.test(await hint.textContent()) && await inside());
    if (target === "#rule-set") await page.screenshot({ path: join(OUT, `hint-ru-${label}.png`) });
  }
  await page.click('#tabs [data-tab="live"]');
  for (const target of ["#stages li:nth-child(4)", "#checks li:nth-child(2)"]) { // redrawn while the mouse rests on them
    await away();
    await page.locator(target).hover();
    await hint.waitFor();
    await page.waitForTimeout(700);
    check(`hints-${label}: stays on ${target}`, await hint.isVisible());
  }
  await away();
  await page.click('[data-source="robot"]');
  await page.locator('[data-hint="parrot"]').hover();
  await hint.waitFor({ timeout: 3000 }).catch(() => undefined);
  check(`hints-${label}: on a locked switch`, await hint.isVisible());
  await away();
  const touch = (type, selector) => page.locator(selector).first().evaluate((el, name) => {
    const r = el.getBoundingClientRect();
    el.dispatchEvent(new PointerEvent(name, { bubbles: true, cancelable: true, pointerType: "touch", clientX: r.x + 5, clientY: r.y + 5 }));
  }, type);
  await touch("pointerdown", "#play");
  await page.waitForTimeout(700);
  check(`hints-${label}: a long press on a button`, await hint.isVisible());
  await touch("pointerup", "#play");
  await page.locator("#play").evaluate((el) => el.click());
  await page.waitForTimeout(300);
  check(`hints-${label}: which does not press it`, await page.textContent("#play") === "Play" && await hint.isVisible());
  await touch("pointerdown", "h2 [data-hint=gate]");
  await touch("pointerup", "h2 [data-hint=gate]");
  check(`hints-${label}: a tap on a heading`, await hint.isVisible());
  await page.click('#tabs [data-tab="settings"]');
  await page.selectOption("#hint-language", "off");
  await page.locator('[data-setting="mode"]').hover();
  await page.waitForTimeout(900);
  check(`hints-${label}: can be switched off`, await hint.isHidden());
  await page.reload();
  await page.waitForSelector('body[data-tab="settings"]');
  check(`hints-${label}: the choice is remembered`, await page.inputValue("#hint-language") === "off");
  await page.selectOption("#hint-language", "en");
}

const SIZES = [["375", 375, 667], ["390", 390, 844], ["430", 430, 932], ["landscape", 844, 390], ["desktop", 1440, 900]]
  .filter(([label]) => !process.env.SIZES || process.env.SIZES.split(",").includes(label));
const browser = await chromium.launch();
try {
  for (const [label, width, height] of SIZES) {
    const context = await browser.newContext({ viewport: { width, height }, reducedMotion: "reduce", ignoreHTTPSErrors: true });
    const errors = [];
    const page = await context.newPage();
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(laptop);
    await page.waitForSelector("#states li");
    for (const tab of ["live", "recognition", "settings", "recordings"]) {
      await page.click(`#tabs [data-tab="${tab}"]`);
      await page.waitForSelector(`body[data-tab="${tab}"]`);
      if (tab === "recordings") await page.waitForSelector(".recording");
      check(`${tab}-${label}: only its own sections`, await page.evaluate((name) => [...document.querySelectorAll("main > section")]
        .every((el) => !el.checkVisibility() || el.dataset.on.split(" ").includes(name)), tab));
      if (tab === "recognition") { // one set of rules on, the others off
        await page.waitForSelector("#rule-list li");
        await page.selectOption("#rule-set", "Flexible, confirmed");
        await page.waitForFunction(() => document.querySelectorAll("#rule-list input[type=checkbox]:checked").length === 6);
        await page.fill("#rule-set-name", `Audit ${label}`);
        await page.press("#rule-set-name", "Enter");
        await page.waitForFunction((name) => document.querySelector("#rule-set").value === name, `Audit ${label}`);
        await page.click("#rule-set-delete");
        await page.waitForSelector("#rule-set-delete", { state: "hidden" });
        check(`rules-${label}: saved and deleted`, await page.inputValue("#rule-set") === "Flexible, confirmed", await page.inputValue("#rule-set"));
        await page.locator("#recognition-rules").screenshot({ path: join(OUT, `rules-${label}.png`) });
      }
      if (tab === "live") { // the robot's camera is offered, not connected
        await page.click('[data-source="robot"]');
        await page.waitForSelector('[data-switch="parrot"]:disabled');
        check(`robot-camera-${label}: not connected by itself`, await page.textContent("#robot-text") === "Not connected.");
        await page.locator("#source").screenshot({ path: join(OUT, `robot-camera-${label}.png`) });
      }
      const bare = await unexplained(page);
      check(`${tab}-${label}: every control has a hint`, bare.length === 0, bare.join("; "));
      check(`${tab}-${label}: Play in reach`, await page.isVisible("#play"));
      await audit(page, `${tab}-${label}`);
    }
    await hints(page, label);
    await page.click('#tabs [data-tab="recordings"]');
    await page.click(".recording .primary");
    await page.waitForSelector("#player-picture img");
    await audit(page, `player-${label}`);
    const bare = await unexplained(page);
    check(`player-${label}: every control has a hint`, bare.length === 0, bare.join("; "));
    await page.locator("#near").hover({ position: { x: 30, y: 30 } });
    await page.waitForSelector("#hint:not([hidden])");
    check(`player-${label}: the strip's names have hints`, (await page.textContent("#hint")).startsWith("One bar"), await page.textContent("#hint"));
    await page.locator("#near").hover({ position: { x: 200, y: 30 } });
    await page.waitForSelector("#hint", { state: "hidden" });
    check(`player-${label}: the strip itself shows values`, await page.isVisible("#tip"));
    await page.mouse.move(2, 2);
    const before = await page.locator("#runs thead th").count(); // the recording is shared by all sizes
    await page.selectOption("#rules-choice", label === "375" ? "=Flexible" : "=Fixed 60 %, confirmed");
    await page.click("#rules-go");
    await page.waitForFunction(() => document.querySelector("#rules-text").textContent.includes("done"), null, { timeout: 20000 });
    await page.waitForFunction((n) => document.querySelectorAll("#runs thead th").length >= n, Math.max(2, before));
    check(`player-${label}: judged again with other rules`, (await page.textContent("#runs")).includes("same finds"));
    await page.locator("#whole").focus();
    const title = () => page.textContent("#picture-title");
    const seen = [];
    for (const key of ["Home", "ArrowRight", "Shift+ArrowRight", "s", "End"]) {
      await page.keyboard.press(key);
      await page.waitForTimeout(150);
      seen.push((await title()).match(/\d+/)[0]);
    }
    check(`player-${label}: keyboard steps`, seen.join() === "1,2,12,13,120", seen.join());
    await page.keyboard.press("w"); // "Why?"; without the models it says what is missing
    await page.waitForSelector("#why-picture ul", { timeout: 60000 });
    await audit(page, `why-${label}`);
    await page.keyboard.press("w");
    check(`player-${label}: Why closes`, await page.isHidden("#why-picture"));
    await page.click('#tabs [data-tab="live"]');
    await page.click('#tabs [data-tab="recordings"]');
    check(`player-${label}: still open after another page`, (await title()).startsWith("Picture 120 "), await title());
    await page.reload();
    await page.waitForSelector("#player-picture img");
    await page.keyboard.press("Escape");
    await page.waitForSelector(".recording");
    check(`player-${label}: Escape returns to the list`, await page.isHidden("#player"));
    await page.goBack();
    await page.waitForSelector("#player-picture img");
    check(`player-${label}: Back opens it again`, await page.isVisible("#player"));
    await page.goto(phone);
    await audit(page, `iphone-${label}`);
    check(`${label}: no script errors`, errors.length === 0, errors.join("; "));
    await context.close();
  }
} finally {
  await browser.close();
  server.removeAllListeners("exit");
  server.kill();
  rmSync(data, { recursive: true, force: true });
}
console.log(failures ? `${failures} checks failed; screenshots in ${OUT}` : `all passed; screenshots in ${OUT}`);
process.exit(failures ? 1 : 0);
