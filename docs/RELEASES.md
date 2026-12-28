# Releases and versions

This repository follows the shared release contract in [a-tsygankov/tools `skills/release-engineering`](https://github.com/a-tsygankov/tools/blob/main/skills/release-engineering/SKILL.md) and the default PWA update mechanism in [`skills/pwa-reference/UPDATE.md`](https://github.com/a-tsygankov/tools/blob/main/skills/pwa-reference/UPDATE.md). Local safety rules in [AGENTS.md](../AGENTS.md) still come first.

## Modules and where their versions live

| Module | Version source | Version |
|---|---|---|
| Control UI (PWA) | `ui/package.json` | 0.16.0 |
| Python package and control server | `tiri_parrot/__init__.py` | 0.20.0 |
| Control API wire schema | `SCHEMA` in `tiri_parrot/control_server.py`, `schema` in every status and event | 1 |
| Session log line format | one control-app event per line (same fields as `/api/v1/events`), `tiri_parrot/session_log.py` | follows API schema 1 |
| Cat observation schema | `SCHEMA_VERSION` in `tiri_parrot/perception.py` | 1 |
| Wheel guard model (printable parts) | `MODEL_VERSION` in `hardware/wheel-guards/wheel_guards.py`, copied into `print/params.json` | 0.2.0 (0.1.0 screws, 0.2.0 snap latch) |
| Battery holder and ESP32 camera case (printable parts) | `MODEL_VERSION` in `hardware/power-camera/power_camera.py`, copied into `print/params.json` | 0.1.0 (not printed yet) |
| Robot firmware | stock Parrot firmware, not built here (observed 1.0.101 on 2026-12-12) | external |

The Python package holds the control server, bench driver, diagnostics, video and sound code and the deploy files that run them; it ships as one unit, so it has one version. There is no database and no migration numbering. `tests/test_control_server.py` checks that the table above matches `ui/package.json`, `ui/package-lock.json` and `tiri_parrot.__version__`.

Bump rules: each module that changes in a release is bumped exactly once (patch for compatible fixes, minor for compatible features, major for a breaking contract). Documentation-only changes bump nothing. Wire schemas change only for incompatible changes; added optional fields keep the schema number. Do not bump a module because another one changed. Versions up to `b634e5c` were not recorded; that state counts as 0.1.0 for both the UI and the package.

## Build ids

Every build also carries a build id: the 12-character git commit, from `TIRI_BUILD` or `git rev-parse` (`dev` when neither is available).

- UI: `ui/tools/stamp.mjs` writes `src/build-info.ts` (bundled `UI_VERSION`, `UI_BUILD`) before `tsc`, then stamps `<version>+<build>` into `dist/sw.js` and writes `dist/version.json` last, so a half-finished build never advertises itself.
- Server: `TIRI_BUILD`, else the checkout's commit. The Dockerfile and compose file take `TIRI_BUILD` as a build argument (`TIRI_BUILD=$(git rev-parse --short=12 HEAD) docker compose ... up --build`).

## Runtime diagnostics

- `GET /version.json`: the deployed UI release, `{"ui": "0.2.0", "build": "<commit>"}`, sent with `Cache-Control: no-store` and never cached by the service worker. 404 when the UI is not built.
- `GET /api/v1/version`: `{"server": {"version", "build"}, "api_schema", "observation_schema", "ui"}`.
- The app footer shows `UI <version> (<build>) · server <version> (<build>)`.

## How the installed app updates

1. The running UI version is bundled in code. On startup, on return to the foreground, on `online`, on `pageshow`, when the control link reconnects and every 15 minutes while visible, the app fetches `/version.json` with `cache: "no-store"` and asks the service worker registration to update (registered with `updateViaCache: "none"`).
2. A new release's service worker precaches that release into its own cache (`tiri-shell-<version>+<build>`) and waits. No `skipWaiting()` at install.
3. If `/version.json` differs from the running UI (newer or a rollback), or a new worker is waiting, a notice under STOP says so with **Reload** and **Dismiss**. No notice on first install.
4. Reload is held back ("Reload after stop") while the robot may move: armed, waiting for the hold, or rearm pending. A typed but not submitted token link needs a second tap.
5. Reload posts `{type: "SKIP_WAITING"}` to the waiting worker; only the tab that asked reloads (`controllerchange` plus a flag). Other tabs show the notice again.
6. Activation deletes only this app's older `tiri-shell-*` caches.
7. If a reload did not change the build (for example a stale proxy), the notice says to close and reopen the app and does not offer Reload again for that release.
8. A failed or offline check changes nothing and never blocks the app.

The service worker never caches `/api/` (status, STOP, arming, WebSocket, video, sounds) or `/version.json`. Online launches are network first; offline launches get exactly the release the worker installed.

## Checks

- `cd ui && npm test` (service worker lifecycle, version check, notice rules) and `python -m unittest discover -s tests -v` (headers, diagnostics, version consistency).
- CI container smoke test: `/version.json` is `no-store` and matches `ui/package.json` plus the commit; `/api/v1/version` reports the same build; `/sw.js` carries the release.
- UI audit (overflow, 44 px targets, names, WCAG AA contrast, focus ring, STOP visible) at 375/390/430, landscape and desktop: `node ui/tools/ui-audit-check.mjs [outDir]` (not in CI).
- Simulator audit (axe-core rules, overflow, target sizes, player keys) on phone and desktop sizes: `PYTHON=.venv/bin/python node ui/tools/sim-audit-check.mjs [outDir]` (not in CI).
- The simulator pages compare their version with `dist/version.json` at start, on return to the page and on reconnect, and show a notice when it differs. They are not installable: the simulator runs only on the owner's computer.
- Browser test of the update flow with two builds: `node ui/tools/pwa-update-check.mjs` (Chromium via Playwright, not run in CI). Record the result in [JOURNAL.md](JOURNAL.md).
- Not yet verified: iOS Safari, an installed standalone app on a phone, and a real deployment on the Home Assistant box. A green CI build is not evidence of deployment; after deploying, check `/version.json` and `/api/v1/version` on the box.
