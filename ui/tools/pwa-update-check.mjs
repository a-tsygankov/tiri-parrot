// Browser test of the installed-app update flow, against two real builds served by
// the real control server (simulation only). Follows the test list in
// a-tsygankov/tools skills/pwa-reference/UPDATE.md.
//
//   cd ui && npm ci && node tools/pwa-update-check.mjs
//
// Needs Playwright with Chromium (resolved through NODE_PATH or a local install;
// not a dependency of the app). Not run in CI. Prints one line per check and exits
// non-zero on the first failure. Uses localhost, which browsers treat as secure.
import { execFileSync, spawn } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const UI = fileURLToPath(new URL("..", import.meta.url));
const REPO = join(UI, "..");
const TOKEN = "pwa-update-check-token-0123456789";
const PORT = 18000 + Math.floor(Math.random() * 1000);
const ORIGIN = `http://localhost:${PORT}`;
const work = mkdtempSync(join(tmpdir(), "tiri-pwa-"));

function build(name, version, buildId, mutate = () => {}) {
  const dir = join(work, name);
  for (const p of ["index.html", "styles.css", "manifest.webmanifest", "icons", "src", "sw", "tools", "package.json", "tsconfig.json", "tsconfig.sw.json"]) {
    cpSync(join(UI, p), join(dir, p), { recursive: true });
  }
  const pkg = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
  pkg.version = version;
  writeFileSync(join(dir, "package.json"), JSON.stringify(pkg));
  const env = { ...process.env, TIRI_BUILD: buildId };
  const tsc = join(UI, "node_modules", "typescript", "bin", "tsc");
  execFileSync("node", ["tools/stamp.mjs"], { cwd: dir, env });
  execFileSync("node", [tsc, "-p", "tsconfig.json"], { cwd: dir, env });
  execFileSync("node", [tsc, "-p", "tsconfig.sw.json"], { cwd: dir, env });
  execFileSync("node", ["tools/stamp.mjs", "--finish"], { cwd: dir, env });
  mutate(dir);
  return dir;
}

const served = join(work, "served");
/** "Deploy": copy assets, then the version manifest last, like the real build. */
function deploy(dir) {
  rmSync(served, { recursive: true, force: true });
  cpSync(dir, served, { recursive: true, filter: (src) => !src.endsWith("version.json") });
  cpSync(join(dir, "dist", "version.json"), join(served, "dist", "version.json"));
}

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` (${detail})` : ""}`);
  if (!ok) failures += 1;
}

async function waitFor(page, fn, arg, timeout = 15000) {
  try {
    await page.waitForFunction(fn, arg, { timeout, polling: 100 });
    return true;
  } catch {
    return false;
  }
}

const noticeVisible = (p) => p.evaluate(() => !document.getElementById("update").hidden);
const noticeText = (p) => p.evaluate(() => document.getElementById("update-text").textContent);
const footer = (p) => p.evaluate(() => document.getElementById("version").textContent);
const recheck = (p) => p.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));

const A = build("a", "0.2.0", "aaaaaaaaaaaa");
const B = build("b", "0.3.0", "bbbbbbbbbbbb");
const BROKEN = build("broken", "0.4.0", "cccccccccccc", (dir) => rmSync(join(dir, "icons", "apple-touch-icon.png")));
deploy(A);

const server = spawn("python3", ["-m", "tiri_parrot.control_server", "--port", String(PORT), "--token", TOKEN, "--ui-dir", served],
  { cwd: REPO, stdio: ["ignore", "pipe", "inherit"] });
await new Promise((resolve) => server.stdout.once("data", resolve));

const browser = await chromium.launch();
try {
  const context = await browser.newContext();
  const page1 = await context.newPage();
  await page1.goto(ORIGIN + "/");
  check("first install takes control", await waitFor(page1, () => navigator.serviceWorker.controller !== null));
  await page1.evaluate(() => caches.open("other-app-cache"));
  await page1.waitForTimeout(500);
  check("no notice on first install", !(await noticeVisible(page1)));
  check("footer shows the running UI", (await footer(page1)).startsWith("UI 0.2.0 (aaaaaaa)"), await footer(page1));
  check("footer shows the server version", await waitFor(page1, () => /server \d+\.\d+\.\d+/.test(document.getElementById("version").textContent)), await footer(page1));

  const page2 = await context.newPage();
  await page2.goto(ORIGIN + "/");
  await waitFor(page2, () => navigator.serviceWorker.controller !== null);
  // A tab that stays open on the old release, untouched, until page1 updates.
  const page4 = await context.newPage();
  await page4.goto(ORIGIN + "/");
  await waitFor(page4, () => navigator.serviceWorker.controller !== null);
  await page4.fill("#token-input", "half-typed link");

  // A release whose precache fails ends redundant and is not offered as ready.
  deploy(BROKEN);
  await recheck(page1);
  await page1.waitForTimeout(2000);
  check("failed release leaves no waiting worker", await page1.evaluate(async () => (await navigator.serviceWorker.getRegistration()).waiting === null));

  deploy(B);
  await recheck(page1);
  check("new release: notice shown", await waitFor(page1, () => !document.getElementById("update").hidden && document.getElementById("update-text").textContent.includes("0.3.0")), await noticeText(page1));
  check("new release: worker installed and waiting", await waitFor(page1, async () => (await navigator.serviceWorker.getRegistration()).waiting !== null));
  check("page state intact while waiting", (await footer(page1)).startsWith("UI 0.2.0"));

  // Reload is held back while the robot may move.
  await page2.evaluate(() => sessionStorage.setItem("tiri-control-token", "pwa-update-check-token-0123456789"));
  await page2.fill("#token-input", "");
  await page2.reload();
  await waitFor(page2, () => document.getElementById("link-text").textContent === "live");
  await recheck(page2);
  await waitFor(page2, () => !document.getElementById("update").hidden);
  await page2.click("#arm");
  check("reload blocked while armed", await waitFor(page2, () => document.getElementById("update-reload").disabled === true), await noticeText(page2));
  await page2.click("#stop");
  check("reload allowed again after STOP", await waitFor(page2, () => document.getElementById("update-reload").disabled === false));

  // Dismiss hides it for this page only.
  await page2.click("#update-dismiss");
  check("dismiss hides the notice", !(await noticeVisible(page2)));

  // Typed input needs a second tap; then only page1 reloads.
  await page1.fill("#token-input", "draft");
  await page1.click("#update-reload");
  check("draft asks before reloading", (await noticeText(page1)).includes("clears the link you typed") && (await footer(page1)).startsWith("UI 0.2.0"));
  await Promise.all([page1.waitForEvent("load", { timeout: 15000 }), page1.click("#update-reload")]);
  check("reload loads the new release", await waitFor(page1, () => document.getElementById("version").textContent.startsWith("UI 0.3.0 (bbbbbbb)")), await footer(page1));
  await page1.waitForTimeout(1000);
  check("no notice after updating", !(await noticeVisible(page1)), await noticeText(page1));
  check("server version after reload", await waitFor(page1, () => /server 0\.\d+\.\d+/.test(document.getElementById("version").textContent)), await footer(page1));
  check("other tab not reloaded, draft kept", (await page4.inputValue("#token-input")) === "half-typed link" && (await footer(page4)).startsWith("UI 0.2.0"), await footer(page4));
  check("other tab shows the notice again", await waitFor(page4, () => !document.getElementById("update").hidden), await noticeText(page4));
  // A tab that loaded the new files from the network while the old worker was active
  // (network-first) is already current: it shows nothing once the worker activates.
  check("tab already on the new release shows no notice", await waitFor(page2, () => document.getElementById("update").hidden), await noticeText(page2));
  const keys = await page1.evaluate(() => caches.keys());
  check("old app caches removed, other app's kept", keys.includes("tiri-shell-0.3.0+bbbbbbbbbbbb") && keys.includes("other-app-cache") && !keys.some((k) => k.includes("0.2.0")), keys.join(","));

  // Offline launch serves the installed release.
  await context.setOffline(true);
  const page3 = await context.newPage();
  await page3.goto(ORIGIN + "/");
  check("offline launch serves the new release", (await footer(page3)).startsWith("UI 0.3.0"), await footer(page3));
  check("offline launch shows no update claim", !(await noticeVisible(page3)));
  await page3.close();
  await context.setOffline(false);

  // Rollback is recognised.
  deploy(A);
  await recheck(page1);
  check("rollback is offered and named", await waitFor(page1, () => /rollback/.test(document.getElementById("update-text").textContent)), await noticeText(page1));
} finally {
  await browser.close();
  server.kill("SIGTERM");
  rmSync(work, { recursive: true, force: true });
}
console.log(failures ? `${failures} check(s) failed` : "all checks passed");
process.exit(failures ? 1 : 0);
