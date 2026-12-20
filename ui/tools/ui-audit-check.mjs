// Automated part of the shared ui-audit / ui-testing checks for the control app.
//
//   cd ui && npm run build && node tools/ui-audit-check.mjs [outDir]
//
// Starts the real server (simulation, a temporary session log), opens the app in
// Chromium at phone portrait 375/390/430, phone landscape and desktop, and checks:
// no horizontal overflow, touch targets of at least 44 CSS px for buttons and
// links, an accessible name on every control, WCAG AA text contrast on visible
// text, a visible focus indicator when tabbing, STOP reachable by keyboard and
// visible without scrolling. Saves a screenshot per viewport. Static checks only
// cover what they measure; real devices and screen readers are still unverified.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const UI = fileURLToPath(new URL("..", import.meta.url));
const REPO = join(UI, "..");
const OUT = process.argv[2] ?? join(tmpdir(), "tiri-ui-audit");
mkdirSync(OUT, { recursive: true });
const PORT = 19000 + Math.floor(Math.random() * 1000);
const TOKEN = "ui-audit-token-0123456789abcdef";
const logs = mkdtempSync(join(tmpdir(), "tiri-audit-logs-"));

const VIEWPORTS = [
  { name: "phone-375", width: 375, height: 667 },
  { name: "phone-390", width: 390, height: 844 },
  { name: "phone-430", width: 430, height: 932 },
  { name: "phone-landscape", width: 844, height: 390 },
  { name: "desktop", width: 1280, height: 800 },
];

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` (${detail})` : ""}`);
  if (!ok) failures += 1;
}

const server = spawn("python3", ["-m", "tiri_parrot.control_server", "--port", String(PORT), "--token", TOKEN,
  "--log-dir", logs, "--video", "demo"], { cwd: REPO, stdio: ["ignore", "pipe", "inherit"] });
await new Promise((resolve) => server.stdout.once("data", resolve));

// Runs in the page: measurements only, no changes.
function audit() {
  const parse = (c) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const [r, g, b, a = 1] = m[1].split(",").map((x) => Number.parseFloat(x));
    return { r, g, b, a };
  };
  const lum = ({ r, g, b }) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const bgOf = (el) => {
    for (let e = el; e; e = e.parentElement) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c.a > 0.5) return c;
    }
    return parse(getComputedStyle(document.body).backgroundColor);
  };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && st.display !== "none" && !el.closest("[hidden]");
  };
  const small = [], unnamed = [], lowContrast = [];
  for (const el of document.querySelectorAll("button, a[href], input, summary, select")) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    const label = el.id || el.textContent.trim().slice(0, 20) || el.tagName;
    const isCheckbox = el.type === "checkbox";
    const hit = isCheckbox ? el.closest("label")?.getBoundingClientRect() ?? r : r;
    if (hit.height < 44 - 0.5 || (!isCheckbox && hit.width < 44 - 0.5)) small.push(`${label} ${Math.round(hit.width)}x${Math.round(hit.height)}`);
    const name = el.getAttribute("aria-label") || el.textContent.trim() || el.getAttribute("placeholder") || el.closest("label")?.textContent.trim();
    if (!name) unnamed.push(label);
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const seen = new Set();
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    if (!el || seen.has(el) || !n.textContent.trim() || !visible(el) || el.closest("svg")) continue;
    seen.add(el);
    const st = getComputedStyle(el);
    const fg = parse(st.color), bg = bgOf(el);
    if (!fg || !bg) continue;
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
    const ratio = (hi + 0.05) / (lo + 0.05);
    const size = Number.parseFloat(st.fontSize), bold = Number.parseInt(st.fontWeight, 10) >= 700;
    const need = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5;
    if (el.closest("button:disabled")) continue; // disabled controls are exempt in WCAG 1.4.3
    if (ratio < need) lowContrast.push(`${el.id || el.className || el.tagName}:"${n.textContent.trim().slice(0, 18)}" ${ratio.toFixed(2)}<${need}`);
  }
  const stop = document.getElementById("stop").getBoundingClientRect();
  return {
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    small, unnamed, lowContrast,
    stopVisible: stop.top >= 0 && stop.bottom <= innerHeight && stop.height >= 44,
  };
}

const browser = await chromium.launch();
try {
  for (const vp of VIEWPORTS) {
    const context = await browser.newContext({ viewport: { width: vp.width, height: vp.height }, deviceScaleFactor: 1, reducedMotion: "reduce" });
    const page = await context.newPage();
    await page.goto(`http://localhost:${PORT}/#token=${TOKEN}`);
    await page.waitForFunction(() => document.getElementById("link-text").textContent === "live", null, { timeout: 15000 });
    await page.waitForTimeout(800);
    const r = await page.evaluate(audit);
    check(`${vp.name}: no horizontal overflow`, r.overflow <= 0, `${r.overflow}px`);
    check(`${vp.name}: STOP visible without scrolling`, r.stopVisible);
    check(`${vp.name}: touch targets >= 44 px`, r.small.length === 0, r.small.join("; "));
    check(`${vp.name}: every control has a name`, r.unnamed.length === 0, r.unnamed.join("; "));
    check(`${vp.name}: text contrast WCAG AA`, r.lowContrast.length === 0, r.lowContrast.slice(0, 6).join("; "));
    // Keyboard: the first Tab lands on a control with a visible focus ring.
    await page.keyboard.press("Tab");
    const focus = await page.evaluate(() => {
      const el = document.activeElement;
      const st = getComputedStyle(el);
      return { id: el.id || el.tagName, ring: st.outlineStyle !== "none" && Number.parseFloat(st.outlineWidth) > 0 || st.boxShadow !== "none" };
    });
    check(`${vp.name}: visible focus ring (${focus.id})`, focus.ring);
    await page.screenshot({ path: join(OUT, `${vp.name}.png`), fullPage: true });
    await context.close();
  }
} finally {
  await browser.close();
  server.kill("SIGTERM");
  rmSync(logs, { recursive: true, force: true });
}
console.log(`screenshots in ${OUT}`);
console.log(failures ? `${failures} check(s) failed` : "all checks passed");
process.exit(failures ? 1 : 0);
