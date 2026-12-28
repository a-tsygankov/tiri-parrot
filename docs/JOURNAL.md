# Development journal (append only)
## 2026-12-11 UTC / 2026-12-10 Eastern — bootstrap
- Goal: establish Tiri-Parrot as supervised prey-like play with repeatable agent handoffs.
- Repository initially empty; initialized README and added scenario, architecture, handoff, agent rules and dependency-free simulation/test skeleton.
- Decisions: Python 3.11+ first, stock firmware, external room vision preferred, immutable safety envelope, no real transport in initial code.
- Sources: official Parrot SDK/samples/API and 2013 feline environmental needs guidelines; links in architecture/scenarios.
- Reproduce: python -m unittest discover -s tests -v; python -m tiri_parrot.demo.
- Validation: hardware and deployment not attempted. Local Python execution not yet recorded in this entry; append actual test evidence when available.
- Next: read-only diagnostics, upstream license/revision review, mock protocol, replay schema and hardware bench plan.

### Offline validation evidence
- Tested source revision 304f595cae16d81cd7a739cc2d5da4b641917f61. Direct git clone failed in the execution container (DNS unavailable for github.com); retrieved four Python files through GitHub connector and reconstructed locally. Verified all four with git hash-object against returned blob SHAs (all matched).
- Environment: Python 3.13.5, Linux 6.18.64 x86_64.
- python -m unittest discover -s tests -v: 6 tests passed (including 11 fail-closed subcases), 0 failures, 0.001s.
- python -m tiri_parrot.demo: 0.0s retreat 0.15 m/s; 0.5s observe 0; 4.0s retreat 0.15; 4.2s freeze-for-catch 0; 5.0s latched 0. Simulation only.
- No tests of network, real camera, motors, watchdog, stopping distance, cat or HA. CI not yet configured.

## 2026-12-11 UTC — audio direction approved
- Owner agreed to investigate native custom playback first and consider ESP32 audio/sensor extension.
- Reviewed manual, C# library feature list, vendor v1.99 download listing and community extraction/shell projects; linked sources in AUDIO.md. Arbitrary playback remains unverified. No firmware downloaded or extracted, no hardware or code tests performed; docs-only change. Next: A0 offline firmware inventory, then A1 read-only bench inventory alongside M1.

## 2026-12-11 UTC — A0 offline firmware research and inventory
- Branch research/audio-inventory. Read vendor firmware support page and official OSS component list (1.99.0), SDK release compatibility and API audio support. ALSA library confirmed; no arbitrary original-model playback verified.
- Attempt: curl -fL --connect-timeout 5 --max-time 15 -o jpsumo_update.plf https://www.parrot.com/files/s3fs-public/firmware/jpsumo_update.plf. Result curl (6): Could not resolve host: www.parrot.com. No firmware obtained or extracted.
- Added read-only CLI and 4 fixture tests, no dependency or live transport. Local reconstructed files matched repository blob hashes: firmware_inventory.py 4cdc51fd9cad3c48e956b8cb1c628f9891b5a834; test_firmware_inventory.py 4a420e0f11fb9835b71f3a1abbd55b447ec7e7a9. Python 3.13.5; python -m unittest discover -s tests -v in isolated workspace containing only new tests: 4 passed, 0 failed, 0.011s. Existing simulator suite not rerun. No device, network, audio or pet tests. Next A0 actual extraction on network-enabled host, then A1 bench read-only inventory and M1 discovery.

## 2026-12-11 UTC — extract 1.99.0 and review initial PR
- Starting checkout main 4e78838, clean. Ran `git fetch origin --prune`, `git switch --track origin/research/audio-inventory`, `git diff main...HEAD`, `gh pr view 1 --json state,baseRefName,headRefName,headRefOid,mergeable,reviewDecision,statusCheckRollup,url`. PR head aa7070f, mergeable, no checks.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 10 in 0.028s, OK (1 symlink skip). `python -m tiri_parrot.demo` at 0.0/0.5/4.0/4.2/5.0s returned retreat-burst 0.15, observe 0, retreat-burst 0.15, freeze-for-catch 0, latched 0 m/s.
- `curl.exe -fLsS --max-time 60 -o local/firmware/jpsumo_update.plf https://www.parrot.com/files/s3fs-public/firmware/jpsumo_update.plf` returned 404. `curl.exe -fLsS --max-time 90 -o local/firmware/jpsumo_update.plf https://raw.githubusercontent.com/B1y0nd/ParrotExtraction/781e8e7237e117cfcf027d0b87835b7045e2d87e/parrot/Jumping_Sumo/jpsumo_update.plf` succeeded. Confirmed digest and LFS pointer in AUDIO.md.
- WSL Alpine 3.24, disposable /tmp/tiri-a0-199 chroot with Python 3.14.11. `unshare -n chroot . /usr/bin/python3 -I /run.py` ran the pinned ParrotExtraction.py with `-r /jpsumo_update.plf -w /out -i` after clearing supplementary groups and dropping UID/GID to 65534. Output: 594 files, 85 directories, 318 symlinks, zero unknown types. No extracted programs executed.
- `unshare -n chroot . /usr/bin/python3 -I /firmware_inventory.py --archive /jpsumo_update.plf --root /out/jpsumo_update/filesystem` yielded 88 candidates, zero warnings. Inspected init_sound and strings in dragon-prog, portaudio.so and tala.so. See AUDIO.md. Next: diagnostics with offline transport tests. No hardware connected.

## 2026-12-11 UTC — M1 diagnostics, tests and PR review

- Added socket-free default, opt-in explicitly bound TCP discovery and one bounded UDP state observation. Fixtures use a local TCP/UDP peer and assert exact outbound state query and ACK bytes. Reads battery, camera state and stream fragment counts. No stream activation, image storage, live robot, firmware flash, motors or playback.
- Reviewed PR #1 against main. Fixed Windows junction traversal in the offline inventory and covered it with a real junction. Reviewed staged paths and protocol references in ARCHITECTURE.md. No upstream implementation imported. A0 evidence was pushed as 0d6c7c7.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 16 in 0.432s, OK (skipped=1, symlink privilege). `python -m tiri_parrot.diagnostics` returned {"mode": "dry-run", "network_attempted": false}.
- Alpine Python 3.14.11: initial discovery using `-t /project` failed because tests is not a package. `wsl -d kiri -- env PYTHONPATH=/project chroot /tmp/tiri-a0-199 /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 16 in 0.412s, OK (skipped=1, Windows junction). Linux symlink and Windows junction tests each passed on their native system.
- `python -m tiri_parrot.demo` on Windows and `wsl -d kiri -- env PYTHONPATH=/project chroot /tmp/tiri-a0-199 /usr/bin/python3 -m tiri_parrot.demo` both produced:
```text
 0.0s distance=1.8m speed=0.15m/s retreat-burst
 0.5s distance=1.7m speed=0.00m/s observe
 4.0s distance=1.3m speed=0.15m/s retreat-burst
 4.2s distance=0.7m speed=0.00m/s freeze-for-catch
 5.0s distance=1.5m speed=0.00m/s latched
```
- Next milestone: supervised read-only hardware validation and confirmation of the available PCM device and ownership. Bench timing, real camera reception and custom playback remain unmeasured.

## 2026-12-11 05:24 UTC — PR #1 merged and verified
- Pushed 375172b to research/audio-inventory. Ran `gh pr merge 1 --merge --match-head-commit 375172bb1218acc25bae84767ed00da375801daf`; `gh pr view 1 --json state,mergedAt,mergeCommit` returned MERGED at 05:24:18Z, commit 8f47cc03da6057b44eb52da317ebfd7c3e1a6f67. GitHub reported no configured checks.
- `git fetch origin`, `git switch main`, `git merge --ff-only origin/main`, `git status --short --branch` confirmed clean, synchronized main. Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 16 in 0.434s, OK (same symlink skip). `python -m tiri_parrot.demo` reproduced all five lines above, ending latched at 0.00 m/s. Next step remains the supervised read-only bench milestone.

## 2026-12-11 UTC — offline bench settings query

- Started at ce21d89, Windows Python 3.13.1, `git switch -c codex/bench-settings`. Implemented an opt-in settings query and sanitized event decoding. Consulted Parrot’s [common definitions](https://github.com/Parrot-Developers/arsdk-xml/blob/2299c689be5951fa2104793e0154b0b5b1896c03/xml/common.xml) and [original Sumo audio definitions](https://github.com/Parrot-Developers/arsdk-xml/blob/d8a86c226384ca33452b48787ea6a94ca5d45934/xml/jpsumo.xml), BSD-3-Clause. No upstream code imported.
- `python -m unittest discover -s tests -v` initially caught a one-byte length error in the synthetic version fixture. Corrected the fixture and reran: 18 tests in 0.843s, OK (17 passed, symlink privilege skip). The loopback peer verified the single query and event ACKs in both modes. `python -m tiri_parrot.diagnostics --settings` returned {"mode": "dry-run", "network_attempted": false}.
- `python -m tiri_parrot.demo` returned retreat-burst 0.15 at 0.0s, observe 0 at 0.5s, retreat-burst 0.15 at 4.0s, freeze-for-catch 0 at 4.2s and latched 0 m/s at 5.0s. `git diff --check` passed. No device contacted. The owner reported a red charge LED around 20 minutes; battery percentage and pack health are unknown. Next: supervised, route-verified bench reads.

## 2026-12-11 07:56 UTC — bench settings review and merge

- Windows, Python 3.13.1. Reviewed `git diff origin/main...HEAD`, including query bytes, event filters and dry-run dispatch. `git diff --check origin/main...HEAD` passed. `python -m unittest discover -s tests -v` ran 18 in 0.853s, OK (one symlink skip). `python -m tiri_parrot.diagnostics --settings` returned dry-run, network_attempted false. Demo matched the five lines in the M1 entry.
- `gh pr create --draft --head codex/bench-settings --base main --title "Read Jumping Sumo firmware and audio settings" --body-file local/bench-settings-pr.md` opened #2. `gh pr ready 2` and `gh pr merge 2 --merge --match-head-commit (git rev-parse HEAD)` merged tested head 043553b. `gh pr view 2 --json state,mergeCommit,mergedAt` confirmed MERGED at 07:56:07Z, 0ae6bf32fd06c88a8d5a80d44551342b10f3a581. No GitHub checks configured. `git diff --exit-code 043553b HEAD --` verified identical merged content after fast-forward. Next: offline audio evidence.

## 2026-12-11 UTC — stock prompt routing and PCM metadata

- `git switch -c codex/native-audio-evidence`. WSL Alpine extracted filesystem: `sed -n "12,46p;94,129p" media/audio/tala.xml`, `sha256sum media/audio/tala.xml`, `cat etc/init.d/init_sound`. Verified prompt mapping and software master volume in AUDIO.md. No extracted binary executed.
- Implemented saved listing summarizer on the bench host. `python -m tiri_parrot.pcm_inventory local/pcm-fixture.txt` with synthetic text produced all_rows_recognized true, playback_devices_observed 1, capture_devices_observed 0, source saved_proc_asound_pcm.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 21 in 0.857s, OK (one symlink skip). Alpine Python 3.14.11, after copying current sources to /project: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 21 in 0.827s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned retreat-burst 0.15, observe 0, retreat-burst 0.15, freeze-for-catch 0 and latched 0 m/s at 0.0, 0.5, 4.0, 4.2 and 5.0s. Local-only follow-up; no device contact. Next: compare with live registration if a documented read-only source is available.

## 2026-12-11 UTC — native audio evidence review
- Ran `git push -u origin codex/native-audio-evidence` and `gh pr create --draft --head codex/native-audio-evidence --base main --title "Document native prompt routing and summarize saved ALSA listings" --body-file local/native-pr.md` (PR #3). Reviewed `git diff origin/main...HEAD`. Synthetic row "00-00: dev : playback 2 : playback 0" reported recognized and counted one device. Fixed ambiguous rows and added a regression test. Valid rows in partial input still count.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 22 in 0.853s, OK (one symlink skip). `python -m tiri_parrot.demo` reproduced retreat-burst, observe, retreat-burst, freeze-for-catch and latched at 0.0/0.5/4.0/4.2/5.0s, ending at zero speed. `git diff --check` passed. Hardware validation pending. Next: verify merge and exercise simulator interlocks offline.

## 2026-12-11 UTC — merge verification and offline simulator interlocks

- Ran `gh pr ready 3`, `gh pr merge 3 --merge --match-head-commit (git rev-parse HEAD)`, and `gh pr view 3 --json state,mergeCommit,mergedAt`. GitHub returned MERGED at 08:05:39Z, commit 9fa3c32c4f6d859b7741cc7da0343a7ad11b365c. No CI configured. After `git fetch origin main`, `git switch main` and `git merge --ff-only origin/main`, `git diff --exit-code codex/native-audio-evidence HEAD` confirmed identical merged content.
- `git switch -c codex/simulator-interlocks`. A synthetic observation with owner_held set to the string "false" produced a 0.15 m/s retreat intent. Before the fix, `python -m unittest discover -s tests -p test_core.py` failed 24 subcases across the four permission flags and two modes. Only explicit boolean true now satisfies each permission. Tests cover valid motion, malformed permission and subsequent valid input after latching.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 23 in 0.857s, OK (one symlink skip). Alpine Python 3.14.11, after copying current sources: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 23 in 0.818s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. `git diff --check` passed. No hardware contact. Next: review simulator change and resume read-only bench observations when supervised.

## 2026-12-11 08:15 UTC — interlock PR review and merge

- Windows Python 3.13.1. Ran `git push -u origin codex/simulator-interlocks`, `gh pr create --draft --head codex/simulator-interlocks --base main --title "Require explicit simulator interlocks" --body-file local/sim-pr.md`. Reviewed `git diff origin/main...HEAD`: bool flags gate motion in both modes and a subsequent healthy observation preserves the latch. No blocking findings. `git diff --check origin/main...HEAD` passed. `python -m unittest discover -s tests -v`: 23 in 0.870s, OK (1 Windows symlink skip). `python -m tiri_parrot.demo` ended latched at zero speed.
- No GitHub CI configured. Ran `gh pr ready 4`, `gh pr merge 4 --merge --match-head-commit (git rev-parse HEAD)`, `gh pr view 4 --json state,mergeCommit,mergedAt`. Confirmed MERGED at 08:15:12Z, commit 8279d08a6f731f5955e44c6a78dd45f0ca1e833f. After `git fetch origin main`, `git switch main`, `git merge --ff-only origin/main`, `git diff --exit-code codex/simulator-interlocks HEAD` confirmed the tested and merged trees matched. Next: offline measurement fault tests.

## 2026-12-11 UTC — invalid clock and distance observations

- `git switch -c codex/simulator-numeric-inputs`. Before changing core, `python -m unittest discover -s tests -p test_core.py` ran 9 with 4 failures and 11 errors. Boolean measurements were accepted by the numeric predicate, and strings or out-of-range integers could raise during observation handling. Added explicit validation before arithmetic and verified latched zero-speed recovery behavior.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 25 in 0.851s, OK (one symlink skip). Alpine Python 3.14.11, with current sources copied into /project: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 25 in 0.819s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s with final reason latched. `git diff --check` passed. Simulation only. Next: review local numeric validation and resume the supervised bench session when ready.

## 2026-12-11 08:22 UTC — numeric validation merge and Windows route preflight

- Reviewed `git diff origin/main...HEAD`, pushed via `git push -u origin codex/simulator-numeric-inputs` and opened PR #5 with `gh pr create --draft --head codex/simulator-numeric-inputs --base main --title "Validate simulator clock and distance readings" --body-file local/numeric-pr.md`. Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 25 in 0.842s, OK (1 symlink skip). `python -m tiri_parrot.demo` ended latched at zero speed. `git diff --check origin/main...HEAD` passed.
- `gh pr ready 5`, `gh pr merge 5 --merge --match-head-commit (git rev-parse HEAD)` and `gh pr view 5 --json state,mergedAt,mergeCommit` confirmed merge 28e9e2ad5ba9390546f2b645ff4dd1728b07098e at 08:22:21Z. No configured CI. After `git fetch origin main`, `git switch main`, `git merge --ff-only origin/main`, `git diff --exit-code codex/simulator-numeric-inputs HEAD` confirmed same tree as the reviewed head.
- `git switch -c codex/bench-route-preflight`. Verified `Find-NetRoute -RemoteIPAddress 127.0.0.1 | Select-Object InterfaceIndex,IPAddress,DestinationPrefix,NextHop` on Windows: source 127.0.0.1, prefix 127.0.0.1/32, next hop 0.0.0.0, both rows interface 1. Documented how to compare source and route before a supervised query. Loopback only; robot route and battery remain unknown.
- Post-merge `python -m unittest discover -s tests -v`: 25 in 0.823s, OK (1 symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. Next: supervised adapter and robot checks when ready.

## 2026-12-11 UTC — publish and review offline route preflight

- Windows PowerShell environment, Python 3.13.1. Ran `git push -u origin codex/bench-route-preflight` and `gh pr create --draft --head codex/bench-route-preflight --base main --title "Document Windows route checks before bench discovery" --body-file local/route-pr.md` (PR #6).
- `Get-NetIPAddress -InterfaceIndex 1 -AddressFamily IPv4` and `Find-NetRoute -RemoteIPAddress 127.0.0.1 -ErrorAction Stop` returned the preferred loopback address and the on-link /32 route on index 1. Review found that Parse also accepted abbreviated IPv4 and IPv6. Tested the replacement TryParse guard from ARCHITECTURE.md with 127.0.0.1 (accepted), 127.1, ::1 and robot.local (rejected).
- `python -m unittest discover -s tests -v` ran 25 in 0.858s, OK (1 Windows symlink skip). `python -m tiri_parrot.demo` produced retreat-burst 0.15, observe 0, retreat-burst 0.15, freeze-for-catch 0 and latched 0 m/s. No robot contact. Next: supervised adapter verification when ready.

## 2026-12-11 08:43 UTC — merge preflight and test silent UDP observations

- Windows Python 3.13.1: verified `git diff --check origin/main...HEAD`, then `python -m unittest discover -s tests -v` ran 25 in 0.850s, OK (1 symlink skip). `gh pr merge 6 --merge --match-head-commit (git rev-parse HEAD)` and `gh pr view 6 --json state,mergedAt,mergeCommit` confirmed MERGED at 08:43:05Z, commit 5f28f0e42cfa2690718fb6e42270f3cdaef6ae7e. GitHub listed no CI checks. After fetching and fast-forwarding main, `git diff --exit-code codex/bench-route-preflight HEAD` confirmed identical trees.
- `git switch -c codex/diagnostic-silence`. Added a peer UDP datagram count to read-only reports. Loopback cases cover accepted discovery with no UDP response in both modes, unknown readings, and the existing responding peers. No hardware contact.
- `python -m unittest discover -s tests -v` ran 26 in 1.682s on Windows, OK (one symlink skip). On Alpine Python 3.14.11 after copying current sources, `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 26 in 1.624s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. Next: supervised verification of the real adapter and robot when ready.

## 2026-12-11 UTC — diagnostic traffic review

- Pushed with `git push -u origin codex/diagnostic-silence`. Ran `gh pr create --draft --head codex/diagnostic-silence --base main --title "Report UDP traffic during read-only diagnostics" --body-file local/silence-pr.md` (PR #7). Reviewed `git diff origin/main...HEAD -- tests tiri_parrot`. Added an offline regression test for incoming traffic with no recognized readings. The synthetic session counted two peer datagrams, one malformed, ignored the unrelated sender, and emitted only the state request.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 27 in 1.698s, OK (one symlink skip). Alpine Python 3.14.11: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 27 in 1.624s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. `git diff --check` passed. No robot contact. Next: verify merge and await supervised hardware readiness.

## 2026-12-11 UTC — single-adapter supervised bench preparation

- Starting main 78f51a2, clean. Ran `git switch -c codex/single-wifi-bench`. Added an offline operator guide and PowerShell wrapper for state/settings diagnostics. It checks adapter identity, stock SSID, preferred source and on-link route before each query. Reports go under ignored local/.
- Windows PowerShell: `powershell.exe -NoProfile -File scripts/bench-wifi.ps1` returned {"mode": "dry-run", "network_attempted": false}. `powershell.exe -NoProfile -File local/bench-wifi-mock.ps1` used simulated interface, WLAN, route, DHCP and Python responses. First harness run failed on a test variable scope; corrected and reran. Wrong interface stopped before querying, valid path issued exactly the two expected commands and wrote both fixture results. No live robot contact.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 27 in 1.714s, OK (one symlink skip). `python -m tiri_parrot.demo` ended latched at 0.00 m/s after retreat-burst, observe, retreat-burst and freeze-for-catch. Next: owner runs the script on the confirmed robot AP with wheels clear, then reconnects and supplies sanitized output. No ALSA device or speaker test.

## 2026-12-11 UTC — custom robot network name

- The owner reported successful dry-run and a prefix check failure before discovery. Removed the factory naming assumption from the wrapper and Windows guide. The entered name must be nonempty and match the connected SSID case-sensitively. The actual network name stays out of the repository.
- Windows: `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed with mocked network and Python commands. Blank and mismatched names produced zero queries; a matching custom name issued the two expected read-only queries. `python -m unittest discover -s tests -v` ran 27 in 1.697s, OK (one symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s, ending latched at 5.0s. No hardware probe during this fix. Next: supervised retry.

## 2026-12-12 02:20 UTC — first supervised robot diagnostics

- Windows laptop, built-in Wi-Fi, bench wrapper at d1bdea7. Owner ran `powershell.exe -NoProfile -File .\scripts\bench-wifi.ps1 -Live`. Read the resulting local JSONL after completion, excluding earlier fixture reports. The raw file stays under ignored local/.
- State: discovery accepted, 12 peer datagrams, battery 8%, camera enabled, 0 fragments and 0 malformed datagrams. Settings: discovery accepted, 0 peer datagrams, all requested values null. No robot-reported firmware, audio settings, live PCM inventory or image verified. No additional hardware probe during analysis. Advised ending the session at the reported charge; cause of the low reading unresolved.
- Offline Windows regression: `python -m unittest discover -s tests -v` ran 27 in 1.699s, OK (one symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s and ended latched. Next: inspect settings-session behavior offline and address battery readiness before another supervised read.

## 2026-12-12 UTC — offline settings silence investigation

- Beginning at 140b37a on codex/single-wifi-bench. Compared the settings query and version event against local/node-reference/lib/constants.js (pinned in ARCHITECTURE.md). The settings request uses common project 0, settings class 2, command 0. The live peer count is incremented before decoding, so settings payload interpretation cannot explain the zero count.
- The wrapper launches independent processes and re-announces a dynamically bound receive port. Synthetic experiment `Get-Content -Raw local/session-order.py | python -` on Windows Python 3.13.1 used a loopback peer that accepted both discoveries but deliberately sent all UDP replies to its first announced port. Observed state 1 datagram, second settings 0, fresh settings-only 1 with fixture version 1.99.0. This establishes plausibility only. Packet loss, request delivery and device state remain unresolved.
- Added -ProbeMode settings/state to select one query; both remains default. `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed exact command, network-name and single-probe checks. `python -m unittest discover -s tests -v` ran 27 in 1.678s, OK (one Windows symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s, ending latched. No hardware contact. Next: settings-only as first query if the battery is ready in a future supervised session.

## 2026-12-12 UTC — single Wi-Fi bench PR review

- `git push -u origin codex/single-wifi-bench` and `gh pr create --draft --head codex/single-wifi-bench --base main --title "Support supervised bench diagnostics on one Wi-Fi adapter" --body-file local/single-wifi-pr.md` opened #8. Compared against origin/main. Review found that independently matching a single expected GUID and one SSID could associate different adapters in multi-interface output. Require exactly one GUID and verify its value before accepting the SSID.
- Windows Python 3.13.1: `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed including rejection of ambiguous adapters with zero queries. `powershell.exe -NoProfile -File scripts/bench-wifi.ps1` returned dry-run with network_attempted false. `python -m unittest discover -s tests -v` ran 27 in 1.651s, OK (1 symlink skip). `python -m tiri_parrot.demo` ended latched at 0 m/s. `git diff --check` passed; GitHub listed no checks. No hardware contact. Next: merge and inspect receipt of settings requests offline.

## 2026-12-12 03:05 UTC — PR #8 merged and verified

- Ran `gh pr ready 8`, `gh pr merge 8 --merge --match-head-commit (git rev-parse HEAD)`, and `gh pr view 8 --json state,mergedAt,mergeCommit`. GitHub confirmed MERGED at 03:05:46Z with commit 70683c3c9b499fd97289b6af81bf236a84f91196. After fetching and fast-forwarding main, `git diff --exit-code codex/single-wifi-bench HEAD` confirmed identical merged and reviewed trees. Next: offline acknowledgment reporting.

## 2026-12-12 UTC — read-only request acknowledgment evidence

- `git switch -c codex/diagnostic-request-ack`. Verified the ACK buffer offset and echoed sequence against the pinned local node-sumo reference documented in ARCHITECTURE.md. Independently added passive recognition to the bounded observation loop. No extra query or retry. Tests cover silent sessions, events without a matching ACK, a matching ACK without settings, wrong IP, wrong buffer, wrong sequence and extra payload.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 28 in 2.116s, OK (one symlink skip). Alpine Python 3.14.11 with current sources copied into /project: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 28 in 2.034s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. `python -m tiri_parrot.diagnostics --settings` returned dry-run with network_attempted false. `git diff --check` passed. No robot contact. Next: review offline change before a future supervised settings-only comparison once battery readiness is established.

## 2026-12-12 03:07 UTC — acknowledgment PR review and merge
- Windows Python 3.13.1. Ran `git push -u origin codex/diagnostic-request-ack` and `gh pr create --draft --head codex/diagnostic-request-ack --base main --title "Observe acknowledgments for read-only diagnostic requests" --body-file local/request-ack-pr.md`. Reviewed `git diff origin/main...HEAD -- tests tiri_parrot`: peer IP, frame type, ACK buffer and echoed sequence checked, no additional sends. No blocking findings. `git diff --check origin/main...HEAD` passed. `python -m unittest discover -s tests -v` ran 28 in 2.133s, OK (one symlink skip). `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed. `python -m tiri_parrot.demo` ended latched at zero speed.
- `gh pr ready 9`, `gh pr merge 9 --merge --match-head-commit (git rev-parse HEAD)` and `gh pr view 9 --json state,mergedAt,mergeCommit` confirmed MERGED at 03:07:33Z, daff468b5e3a9016518822a1c39ad4cd5a7fe1db. GitHub listed no configured checks. After fetching and fast-forwarding main, `git diff --exit-code codex/diagnostic-request-ack HEAD` verified the merged tree. Next: partial settings evidence offline.

## 2026-12-12 UTC — settings end event
- `git switch -c codex/settings-end-event`. Verified settings state class 3 and AllSettingsChanged ID 0 using `rg -n 'SETTINGSSTATE_CMD_ALLSETTINGSCHANGED|COMMON_CLASS_SETTINGSSTATE' local/node-reference/lib/constants.js`. Added a settings-only observed flag for the exact empty-argument event. Covered partial values, a legitimate zero volume, wrong class, trailing data, silence, ACK-only replies and a loopback settings burst. No new network requests.
- Before implementation, `python -m unittest discover -s tests -p test_diagnostics.py` failed as expected (one failure, three missing-field errors). Windows `python -m unittest discover -s tests -v` ran 29 in 2.140s, OK (one symlink skip). Alpine Python 3.14.11, after copying sources: `PYTHONPATH=/project chroot . /usr/bin/python3 -m unittest discover -s /project/tests -v` ran 29 in 2.016s, OK (one Windows junction skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. No hardware contact. Next: review local change before the supervised settings-only comparison once battery readiness is established.

## 2026-12-12 03:11 UTC — settings end event review and merge

- `git push -u origin codex/settings-end-event` and `gh pr create --draft --head codex/settings-end-event --base main --title "Report the end event for read-only settings observations" --body-file local/settings-end-pr.md` opened #10. Reviewed `git diff origin/main...HEAD -- tests tiri_parrot` and local protocol constants. Exact empty-argument event, correct class/ID, settings mode only, later events still processed. No blocking finding. Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 29 in 2.118s, OK (1 symlink skip); `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed; `python -m tiri_parrot.demo` ended latched at zero speed.
- `gh pr ready 10`, `gh pr merge 10 --merge --match-head-commit (git rev-parse HEAD)` and `gh pr view 10 --json state,mergedAt,mergeCommit` confirmed MERGED at 03:11:32Z, commit 56b6ddcfa48d73bcee8b9bc14e7ec7e16b17c4e1. No GitHub checks configured. Fetched and fast-forwarded main, then verified the tested tree with `git diff --exit-code codex/settings-end-event HEAD`. Next: check report isolation offline.

## 2026-12-12 UTC — separate test reports from operator evidence

- `git switch -c codex/isolate-bench-test-reports`. Local inventory found 14 fixture reports and one non-fixture report. Prior offline wrapper tests wrote JSONL to the operator directory. Intercepted Add-Content inside the PowerShell test, parsed its JSON lines in memory, and verified expected per-run probe grouping. Production wrapper unchanged.
- Windows: `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed including fixture report isolation. Compared `Get-ChildItem local/bench-*.jsonl | Get-FileHash | Sort-Object Path | ConvertTo-Json` before and after the suite; names and hashes identical. `python -m unittest discover -s tests -v` ran 29 in 2.143s, OK (one symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s and ended latched. `git diff --check` passed. No robot contact. Next: review local test isolation before a future supervised session.

## 2026-12-12 03:13 UTC — isolate test reports PR merge

- Ran `git push -u origin codex/isolate-bench-test-reports`, `gh pr create --draft --head codex/isolate-bench-test-reports --base main --title "Keep offline test reports out of bench captures" --body-file local/isolation-pr.md`; reviewed the test-side Add-Content override, JSON parsing and per-run grouping. No blocking findings. `git diff --check origin/main...HEAD` passed. Confirmed saved files and hashes via `Get-ChildItem local/bench-*.jsonl | Get-FileHash | Sort-Object Path | ConvertTo-Json` before and after `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` (passed).
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 29 in 2.098s, OK (one symlink skip). `python -m tiri_parrot.demo` ended latched at zero speed. GitHub listed no checks. `gh pr ready 11`, `gh pr merge 11 --merge --match-head-commit (git rev-parse HEAD)`, `gh pr view 11 --json state,mergedAt,mergeCommit` confirmed MERGED at 03:13:41Z, commit a408d9ad2079996a8b5d8d2f36047bc969d1f28f. After fetching and fast-forwarding main, `git diff --exit-code codex/isolate-bench-test-reports HEAD` verified identical trees. Next: verify interrupted bench runs offline.

## 2026-12-12 UTC — interrupted bench run fixtures

- `git switch -c codex/bench-partial-reports`. Simulated a route change after the first probe and a structured error from the second probe. `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed: route mismatch stopped before the second query and retained one state line; the settings error stopped after recording state and settings error in one report. All fixture writes stayed in memory. Before/after report hashes matched.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 29 in 2.123s, OK (one symlink skip). `python -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s and ended latched. `git diff --check` passed. No robot contact. Next: review these local regression tests before a supervised settings-only bench session when battery readiness is established.

## 2026-12-12 03:23 UTC — interrupted bench reports PR review and merge

- `git push -u origin codex/bench-partial-reports` and `gh pr create --draft --head codex/bench-partial-reports --base main --title "Verify partial reports from interrupted bench reads" --body-file local/partial-pr.md` opened #12. Reviewed the diff and exercised both interruption cases. `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` passed. Before/after `Get-ChildItem local/bench-*.jsonl | Get-FileHash | Sort-Object Path | ConvertTo-Json` matched. No blocking findings.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 29 in 2.127s, OK (one symlink skip). `python -m tiri_parrot.demo` ended latched at zero speed. `git diff --check origin/main...HEAD` passed. GitHub listed no configured checks. `gh pr ready 12`, `gh pr merge 12 --merge --match-head-commit (git rev-parse HEAD)`, `gh pr view 12 --json state,mergeCommit,mergedAt` confirmed MERGED at 03:23:22Z, b899ac98e9312ab594b92d7b52d8b8adb9f83e25. After fetching and fast-forwarding main, `git diff --exit-code codex/bench-partial-reports HEAD` verified identical trees. Next: inspect static version evidence.

## 2026-12-12 UTC — extracted version evidence

- `git switch -c codex/firmware-version-evidence`. WSL Alpine, offline extracted root: `cat version.txt`, `grep -Ei "version|product.name|build.date" etc/build.prop`, `sha256sum version.txt etc/build.prop`. Both version fields yielded 1.99.0. File digests are in AUDIO.md. Recomputed the local PLF SHA-256 with firmware_inventory.inventory and decoded three little-endian u32 fields at byte offset 36; tuple (1, 99, 0), archive digest matched the original inventory. No extracted code executed or files copied into the repository.
- Windows `python -m unittest discover -s tests -v`: 29 in 2.095s, OK (one symlink skip). `python -m tiri_parrot.demo` reproduced 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. No robot contact. Next: compare with an actual settings-only bench reading when ready.

## 2026-12-12 04:05 UTC — version evidence PR

- Owner asked to finish and merge codex/firmware-version-evidence. Windows Python: `python -m unittest discover -s tests` ran 29 in 2.187s, OK (one symlink skip). `python -m tiri_parrot.demo` reproduced 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. `git diff --check origin/main...HEAD` passed. Docs-only change; no robot contact. Next: `git push -u origin codex/firmware-version-evidence`, open PR, merge with `--match-head-commit`, fast-forward main.

## 2026-12-12 UTC — consolidate handoff and identify the USB adapter

- On codex/firmware-version-evidence at a9a3b30, main b899ac9. Replaced accumulated handoff snapshots with current implementation, first-session evidence, unresolved battery/settings questions and the next supervised settings-only command. Earlier milestones remain in this append-only journal.
- Windows: `Get-NetAdapter -Physical | Format-Table Name,InterfaceDescription,Status,ifIndex -AutoSize` identified the inserted BUFFALO WLI-UC-GN as Wi-Fi 2, disconnected, index 3. Intel AX211 Wi-Fi was up, index 22. No network was changed or probed. Next: when battery and bench are ready, associate Wi-Fi 2 with the robot and verify the route before a settings-only read.
- Windows Python 3.13.1: `python -m unittest discover -s tests -v` ran 29 in 2.096s, OK (one symlink skip). `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` ended with "Interrupted bench report checks passed". `python -m tiri_parrot.demo` produced retreat-burst 0.15, observe 0, retreat-burst 0.15, freeze-for-catch 0 and latched 0 m/s at 0.0/0.5/4.0/4.2/5.0s. Physical firmware, audio availability and battery capacity remain unresolved.

## 2026-12-20 UTC — adopt the shared release contract in the control app

- Task: follow AGENTS.md "Shared development standards" (a-tsygankov/tools `skills/release-engineering`, `skills/pwa-reference`, read at tools main on 2026-12-20). Branch `claude/project-thread-pig2rp` from main `b634e5c`. Cloud Linux container, Python 3.13.18, Node 22.23.5, Chromium through Playwright. No robot contact, no HA box contact.
- Changes: module inventory in docs/RELEASES.md; `tiri_parrot.__version__` 0.2.0 and ui/package.json 0.2.0 (both were unversioned 0.1.0, both gain compatible features); wire schema 1 and observation schema 1 unchanged. `ui/tools/stamp.mjs` bundles UI version/build and writes `dist/version.json` last; server serves `/version.json` with `no-store` and `GET /api/v1/version`; service worker per shared UPDATE.md (per-release cache, waits, `SKIP_WAITING` on tap, prefix-scoped cleanup, never caches `/version.json` or `/api/`, offline answers from the installed release only); update notice held back while the robot may move. Docker/compose/CI pass `TIRI_BUILD`; CI smoke test checks the manifest, diagnostics and stamped worker. `.gitignore` adds `*.local`, `*.local.*`.
- Commands and results: `cd ui && npm run typecheck` OK; `npm test` 39 pass 0 fail; `npm run build` stamped UI 0.2.0+b634e5cf25b3. `python -m unittest discover -s tests` 210 tests OK (5 skipped). `python -m tiri_parrot.demo` 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0 s, ended latched. `node ui/tools/pwa-update-check.mjs` (two real builds behind the real server on localhost): 22 checks, all passed on two consecutive runs: first install without notice, failed precache leaves no waiting worker, notice for a new release, Reload disabled while armed and enabled after STOP, dismiss, typed link needs a second tap, only the tapping tab reloads, an untouched old tab keeps its typed text and shows the notice, old app caches removed and a foreign cache kept, offline launch serves the new release without an update claim, rollback named.
- Limitations: Docker daemon unavailable in the container, so the image build and smoke test run only in CI. Not verified: iOS Safari, installed standalone app on a phone, the real HA box deployment. Network-first navigation means a tab opened while a new worker waits already runs the new files; it then shows only "a new version of the app is ready" until the worker activates.
- Next: after merge, on the HA box `git pull`, `npm ci && npm run build`, restart, then check `/version.json` and `/api/v1/version` there.
## 2026-12-20 08:45 UTC — printable wheel guards

- Owner reported Tiri bites the wheels and asked for a printable guard design plus material and thickness advice. Sizes from his tape photos: tread diameter ~115 mm, width ~26 mm, track ~188 mm with wheels extended. The wheels are open rings with thin red spokes, so the design adds a fixed side plate over each wheel. Body-top height is an estimate (38 mm above the axle).
- Added `hardware/wheel-guards/` (CadQuery 2.8.0, Python 3.13, Linux cloud container): `pip install cadquery`, `python hardware/wheel-guards/wheel_guards.py`. Report: fenders 47.9 g each, bridge 18.0 g, boots 2 × 24.8 g (163.3 g total, solid); radial and side clearance 3.0 mm; side plate 10 mm above the floor; all outside edges rounded. Intersection checks: 0 mm³ overlap between each fender and the booted wheel grown by 2.9 mm, 0 mm³ below floor + 9.9 mm. 3MF files are unit=millimeter.
- `python -m unittest discover -s tests`: 207 tests OK (5 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. No robot contact.
- Limitations: tape-measure sizes (±2 to 3 mm); body mount untested; guards nearly double robot mass. Next: caliper wheel diameter and body-top height, print one fender plus bridge in PETG, hand-spin fit check, then a bench stop-distance re-check before any cat session.

## 2026-12-20 09:20 UTC — tool-free latch for the wheel guards

- Owner asked for a latch version. Default joint is now `snap`: dovetail rails, centre stop and a 15 × 8 × 2 mm PETG tongue per side whose 1.2 mm barb clicks into a window in the fender strap. Report: root strain 1.6 %, click-in force ~11 N, bridge 15.4 g. Screw version kept (`--set joint=screw`, files in `print/screw/`).
- Interference checks (CadQuery): fender ∩ bridge 0 mm³ latched and with ±0.25 mm X / +0.25 mm Z shifts; pulling a fender out 1 mm overlaps the barb by 6.7 mm³ (locked); pushing in 0.5 mm overlaps the stop (13.5 mm³). Not printed yet.
- Next: print the bridge and one fender to test the click, then measure the body for a clip-on bridge that replaces the tape.


## 2026-12-20 UTC — offline PCMD check and bench receive inventory

- Task: explain offline why PCMD did not move the wheels on firmware 1.0.101 (2026-12-12 session). Branch `claude/project-thread-pig2rp` from main `af1ca77` (PR 28). Cloud Linux, Python 3.13.18. No robot contact.
- Read Parrot arsdk-xml `xml/jpsumo.xml` at acbd609 (BSD-3-Clause), libARNetwork receiver at 2acc725 (BSD-3-Clause) and node-sumo `lib/sumo.js` at 501f072 (MIT); nothing copied. Header, buffer 10, command id `03 00 0000`, argument order and sequence handling match. Differences: 5 %/0.3 s versus 50 in node-sumo examples (most likely cause, unverified), 20 Hz versus 40 Hz, SpeedChanged not known to exist on 1.0.101, posture and alert events never logged. Details in [PCMD-CHECK.md](PCMD-CHECK.md).
- Change: `RobotLink` records received command ids (bounded), last posture event and last alert; bench and stop-harness live reports include them. Python package 0.2.0 → 0.3.0. Names avoid "posture" at module level so the existing no-posture-command guard test still holds.
- `python -m unittest discover -s tests` OK (5 skipped), including two new bench tests. `python -m tiri_parrot.demo` ended latched (0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0 s). Next: zero-only live run reading `posture_last`, `alert_last`, `received_commands`; then one 10 %/0.5 s pulse; a higher ceiling needs Andrey's approval.

## 2026-12-20 UTC — bench mode: control server drives the real robot (wheels up)

- Task: next plan step after PRs 28/29: let the control app drive the real robot on a stand so stop paths can be tested end to end. Andrey asked to continue the plan unsupervised. Branch `claude/project-thread-pig2rp` from main `9682df1`. Cloud Linux, Python 3.13.18, Node 22.23.5. No robot contact.
- Added `tiri_parrot/robot_bridge.py` (`BenchRobot` over `bench.BenchDriver`; m/s to percent at an assumed 2.0 m/s full speed, capped at 10 %; bursts cut at 0.4 s; zero frames on stop/end/shutdown) and `--robot bench --wheels-off-floor --robot-ip --robot-bind` (command line only). Controller uses the robot's link and battery for interlocks and latches `robot-gate-<reason>` when the bench gate latches. UI shows a bench badge, keeps the simulator faults card in bench mode and names robot-gate reasons; version check now times out after 5 s as in the shared helper. Versions: Python package 0.3.0 → 0.4.0, UI 0.2.0 → 0.2.1. Docs: BENCH-ROBOT.md.
- `python -m unittest discover -s tests`: all OK (5 skipped), including 15 new tests in tests/test_robot_bridge.py (virtual-time fake robot that never stops on its own, plus real UDP/TCP loopback). `cd ui && npm run typecheck` OK, `npm test` 41 pass. `node ui/tools/pwa-update-check.mjs` all checks passed. `python -m tiri_parrot.demo` ended latched (0.15/0/0.15/0/0 m/s).
- Limitations: full speed 2.0 m/s is an assumption; the bench gate's 60 s limit ends sessions earlier than play's 120 s; untested on hardware. Next: with Andrey present, zero-only `bench --live` (posture/alert/commands), then this mode on the stand.

## 2026-12-20 UTC — more prey game scenarios (simulation only)

- Task: Andrey asked to keep implementing unsupervised work, including game scenarios. Branch `claude/project-thread-x5409t` from main `541791e`. Cloud Linux container, Python 3.13. No robot, HA box or cat contact.
- Changes: `PlayConfig` gains `skitter_steps`/`skitter_gap_s` (stop-and-go retreats, max 4 steps, gaps ≥ 0.2 s) and `pounce_freeze_mps` (freeze when the cat closes fast, also mid-burst). Defaults keep the original behavior and random sequence. New `tiri_parrot/play_modes.py` with modes `mouse` (default, S03/S04), `nervous` (S02), `skitter` (S06), `sleepy` (S09), each validated against the unchanged `GateLimits`. `play_sim` gains `--mode`, four cat scripts (`stalk-pounce`, `zigzag`, `return-after-hide`, `double-catch`, with an owner `end` action), a pounce invariant and per-run metrics; `--all` now runs 16 scenarios × 4 modes. Decision JSON and CatObservation are unchanged; the control server still creates `mouse` sessions. Python package 0.4.0 → 0.5.0.
- Commands and results: `python -m unittest discover -s tests` ran 238, OK (5 skipped). `python -m tiri_parrot.play_sim --all --check` exit 0, 64 runs, no violations (also seeds 2 and 3). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.
- Limitations: the cat is a script and the room is 1-D; mode numbers are illustrative; no mode is wired into the app yet. Next: let the control app pick a mode at arm time (needs the control app thread), then compare modes with real cat reactions only after the hardware gates.

## 2026-12-20 UTC — control app: bench evidence, session log, UI audit

- Task: Andrey asked to keep implementing what needs no supervision; this thread owns the control app. Branch `claude/project-thread-pig2rp` from main `541791e`. Cloud Linux, Python 3.13.18, Node 22.23.5, Chromium via Playwright. No robot contact.
- Bench evidence: status `robot.bench` (bench mode only, null otherwise): command and motor percent, posture, alert, number of event kinds, gate reason; shown on the Robot card ("not reported" when the robot is silent).
- Session log: `tiri_parrot/session_log.py`, `--log-dir`/`TIRI_LOG_DIR` (systemd `/var/lib/tiri-control/sessions`, container `/data/sessions`). One JSONL file per session, background writer, newest 200 sessions, 5000 lines each, ids validated against the server's own format. `GET /api/v1/sessions` and `/api/v1/sessions/<id>.jsonl`; "Past sessions" card with download links. `session-start` events now carry `source` (additive).
- UI audit (`ui/tools/ui-audit-check.mjs`, shared ui-audit/ui-testing skills): first run found targets under 44 px (Play on this device 28 px, Simulator faults summary 20 px, fault checkboxes 42 px); fixed in styles.css. After the fix all checks pass at 375/390/430 portrait, 844x390 landscape and 1280x800: no overflow, STOP visible, targets ≥ 44 px, named controls, WCAG AA contrast, visible focus ring. One run right after the update test exited with a Node error before printing results; three reruns passed; cause not found.
- Versions: UI 0.2.1 → 0.3.0, Python package 0.5.0 → 0.6.0 (after merging PR 32, which took 0.5.0). CI container smoke test checks `/api/v1/sessions` is enabled.
- `python -m unittest discover -s tests`: 233 run, OK (5 skipped). `cd ui && npm run typecheck` OK, `npm test` 43 pass. `node ui/tools/pwa-update-check.mjs` all passed. `python -m tiri_parrot.demo` ended latched. Unverified: screen readers, iOS Safari, a real phone, the HA box.

## 2026-12-20 UTC — control app: pick a game mode when arming

- Builds on PR 32 (play_modes: mouse, nervous, skitter, sleepy), API agreed with the game scenarios thread. Branch `claude/project-thread-pig2rp` from main `ea262a7`. No robot contact.
- `POST /api/v1/session {"mode": name}` takes any `play_modes.MODES` name ("prey" or omitted = `DEFAULT_MODE`), unknown names 400 `bad-mode`; the session runs `PlaySession(config=mode_config(name, LIMITS), limits=LIMITS)`. Status `behavior.mode` and the `session-start` event carry the resolved name ("mouse", not "prey"). New `GET /api/v1/modes`. Session log summaries include the mode.
- UI: Game picker next to Arm (remembered on the device, locked while armed, summary under it), Behavior card shows the mode and plain-words intent reasons (skitter-step, skitter-gap, pounce-freeze and the rest), Past sessions show the mode. UI 0.3.0 → 0.4.0, package 0.6.0 → 0.7.0.

## 2026-12-20 UTC — multi-frame cat tracking

- Task: Andrey asked to keep implementing unsupervised work, including video recognition and tracking the cat. Branch `claude/project-thread-f0xfkn` from main `a9cf7f9`. Cloud Linux container, Python 3.13.18, opencv-python-headless 4.x for the optional tests. No robot, HA box or footage.
- Added `tiri_parrot/tracking.py` (`TrackingEstimator`, drop-in for `CatEstimator`, now the default), `tiri_parrot/vision_eval.py` (scenarios approach/crossing/retreat/two-cats, seeded `NoisyDetector`, scoring at the play logic's 0.6 confidence), `video evaluate`, `video analyze --estimator/--tracks/--overlay/--summary` and video-file input (`detectors_cv.read_video`, `OverlayWriter`). `Detection.track_id` is an optional field; the detection message adds `track_id` for tracked boxes. YOLOX returns boxes from 0.2 so weak frames can extend tracks. Python package 0.7.0 -> 0.8.0.
- Commands and results: `python -m unittest discover -s tests` ran 258, OK (1 skipped) with OpenCV and the YOLOX weights; without OpenCV, OK (6 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. `python -m tiri_parrot.video` (tracking): 39 observations, 33 cat frames, nearest 0.317 m, last detected False, 0 PCMD. `python -m tiri_parrot.video evaluate` (20 seeds): present while cat in view 84/87/83/87 % tracking vs 46/43/43/54 % per-frame; two-cats speed error 0.14 vs 1.54 m/s; worst p95 farther-than-truth 12-20 % vs 14-138 %. Full table in docs/VIDEO.md.
- Limitations: the noise model is invented; tracker parameters are uncalibrated; after the cat leaves, the coast window reports it present for up to 0.4 s (8.6 % of empty frames in the approach scenario). A public cat video check could not run: upload.wikimedia.org returned 429 and Openverse throttled the container. Next: run `video analyze <cat clip> --detector yolox --overlay` on the laptop, then on bench footage of the robot's camera, and tune thresholds from labelled frames.

## 2026-12-20 UTC — cat recognition on real cat videos

- Task: Andrey asked to find cat videos online and complete the recognition process. Branch `claude/project-thread-f0xfkn` from main `05705a3`. Cloud Linux container, Python 3.13.18, opencv-python-headless 4.14, onnxruntime. Hugging Face hosts were added to the environment allowlist with Andrey's approval; Wikimedia (429) and Openverse (throttled) stayed unusable.
- Data (local only, not committed): 128 clips from Hugging Face `Evave7/Cat_Videos` (8 per behaviour label, seed 1; 448x448, 8 fps, 6139 frames; no licence stated, watermarked stock previews) and Google `cloud-samples-data/video/cat.mp4` and `video/animals.mp4`.
- Findings: YOLOX-Nano found a cat (>= 0.4) in 32 % of frames, Tiny 45 %, S 52 %; preprocessing checked against RGB and normalised variants (both worse). Added `RtDetrDetector` (RT-DETRv2 R18, Apache-2.0, onnx-community export pinned at revision 936f90b6, sha256 583a236a...e7e2; cv2.dnn cannot load it, so onnxruntime) and `yolox-tiny`; `fetch-model --name`. RT-DETR: 74 % of frames. The clips showed duplicate partial boxes dragging confidence down; the tracker now groups tracks overlapping >= 70 % of the smaller box (nearest distance, strongest confidence). Tracking-usable frames with RT-DETR 68 % -> 75 %.
- Commands and results: `python scripts/eval_real_clips.py <clip dir> --detector {yolox-nano,yolox-tiny,rtdetr}` then `--summary` (added in this change; the numbers above came from its first draft, same scoring with `perception.classify` at 0.6); `python -m tiri_parrot.video analyze /tmp/clips/animals.mp4 --detector rtdetr --tracks --overlay ...` gave 175 usable-cat frames, mostly tigers, about 19 non-cat frames. Timing on 4 cores, 640x360: Nano 24 ms, Tiny 47 ms, S 149 ms, RT-DETR 155 ms. Tests listed in the PR.
- Python package 0.8.0 -> 0.9.0. requirements-vision.txt adds onnxruntime (MIT).
- Limitations: no frame-level ground truth (behaviour labels only; a spot check found most Tiny misses had a visible cat); stock footage is not floor-level robot footage; distances are meaningless on these clips. Next: record robot footage on the bench and label a few hundred frames.

## 2026-12-22 UTC — live simulator: real camera, virtual robot

- Task: while parts for the robot are on the way, Andrey asked for a simulator that runs on the laptop like smart-toy's, takes video from the iPhone and sound from the laptop, and shows the decision process, first of all to try cat recognition. Branch `claude/project-thread-ez47mi` from main `7803c79`. Cloud Linux container, Python 3.13.18, Node 22, Chromium via Playwright. No robot, iPhone, laptop or cat contact.
- Added `tiri_parrot/live_sim.py` (engine, loopback page server, optional HTTPS listener for the iPhone), `ui/sim/` and `ui/src/sim/` (TypeScript page), `scripts/run-sim.ps1`, `requirements-sim.txt`, `docs/LIVE-SIM.md`, `tests/test_live_sim.py`, `ui/test/sim-explain.test.ts` and a Windows CI job that runs the setup script. Detector, tracker, play logic and gate are used unchanged. UI 0.4.0 -> 0.5.0, Python package 0.9.0 -> 0.10.0.
- Commands and results: `python -m unittest discover -s tests` ran 286, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. `cd ui && npm run typecheck` OK, `npm test` 51 pass.
- Browser run: Google's sample `cat.mp4`, scaled up and down to imitate an approach, as Chromium's fake camera. RT-DETR recognised the cat at 92-94 %, the robot ran, paused, froze and stopped as the rules say. The iPhone page (iPhone 15 emulation, certificate errors ignored) delivered pictures; the video-file source and saving a marked picture worked.
- Finding: on this 4-core container, shared with the browser, RT-DETR took about 230 ms a frame and results were older than the robot gate's 0.25 s for 94-99 % of the time; YOLOX-Tiny took 68 ms and was still over for 71 % of a 10 s window that included the switch from RT-DETR. The gate limit, the model or the machine has to change before live play. Measure on the laptop first.
- Finding: when a track is lost, a few "cannot tell" frames stop play even for a camera that sees the whole room.
- Limitations: real iPhone Safari, webcam apps and the laptop are untested. The microphone only shows level and loud sounds.

## 2026-12-22 UTC — live simulator: Parrot camera switch

- Task: Andrey asked how to imitate the robot's poor camera with an iPhone, then "Build and restart". Branch `claude/project-thread-ez47mi` from main `ec82cc1`, PR 38. Cloud Linux container, Python 3.13, Node 22, Chromium. No robot or cat contact.
- Added `tiri_parrot/parrot_camera.py` (`Look`, presets, `Degrader`, `Link`), the switch, side-by-side pictures and running score in the simulator, `scripts/eval_real_clips.py --parrot PRESET`, `tests/test_parrot_camera.py`. With the switch on, marks also save the clean picture. UI 0.5.0 -> 0.6.0, Python package 0.10.0 -> 0.11.0.
- Basis: 640x480 at 15 fps from published reviews (one says 320x240). View, blur, light, JPEG quality, delay and loss are estimates.
- Commands and results: `python -m unittest discover -s tests` ran 301, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. `cd ui && npm run typecheck` OK, `npm test` 52 pass. PR 38 CI: 8 of 8 jobs passed on `952ee4e`.
- Clips (24 random from Hugging Face `Evave7/Cat_Videos`, local only; RT-DETR on the first 12): usable for play clean/daylight/lamp light/dim evening = 73/58/57/55 % with RT-DETR, 57/51/46/16 % with YOLOX-Tiny. No frame labels, so wrong boxes count too.
- Laptop (Windows, i9-13900H): `run-sim.ps1 -Phone` restarted on `952ee4e`, page and phone port answer. Recognition median at 640x480: RT-DETR 112 ms, YOLOX-Tiny 42 ms, YOLOX-Nano 20 ms.
- Limitations: real iPhone, webcam apps and the full result age on the laptop are untested. Next: Andrey tries it with an iPhone; compare the presets with the first clip the robot records.

## 2026-12-22 UTC — live simulator: record, replay, compare

- Task: Andrey asked for record and replay in the simulator, with a time to live, longer storage for unusual or interesting data, and recordings usable for testing and comparison. Branch `claude/project-thread-z44npn` on top of `claude/project-thread-ez47mi` (Parrot camera, PR 38). Cloud Linux container, Python 3.13.18, Node 22, Chromium via Playwright. No robot, iPhone, laptop or live cat contact.
- Added `tiri_parrot/sim_recordings.py` (30 s parts, marks, expiry, size limit), `tiri_parrot/sim_replay.py` (live replay, comparison on a virtual clock, command line), `ui/src/sim/recordings.ts` and `recordings-text.ts`, `tests/test_sim_recordings.py`, `ui/test/sim-recordings.test.ts`. `live_sim.py` got small hooks; detector, tracker, play logic and gate are unchanged. UI 0.6.0 -> 0.7.0, Python package 0.11.0 -> 0.12.0.
- Defaults chosen here: ordinary parts 7 days, parts marked by the simulator 30 days, parts kept by hand until deleted, 20 GB in all. Recording is off at every start.
- Commands and results: `python -m unittest discover -s tests` ran 323, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. `cd ui && npm run typecheck` OK, `npm test` 57 pass.
- Browser run: Google's sample `cat.mp4`, scaled to imitate an approach, as the video-file source. 68 s recorded as 896 pictures and 76 MB (about 4 GB an hour), none dropped. The replayed recorded settings gave 82 % of pictures with the cat found, the same as live; YOLOX-Nano on the same pictures 70 %, and missed the small, far cat. Comparing 68 s twice took 103 s. Two command-line comparisons with `--detect-ms 120` and the Parrot camera on wrote identical reports.
- Limitations: the thresholds for "unusual" are guesses until there is footage of Tiri. Not tried on Windows by hand, with a real iPhone or over hours. The recorded cat does not react to the replayed robot.
- User guide: record and replay section with screenshots (same CC0 cat photo) added to `docs/SIM-GUIDE.md` after merging that branch again.

## 2026-12-22 UTC — live simulator: user guide

- Task: Andrey asked for a Markdown document with screenshots on how to use the simulator. Added `docs/SIM-GUIDE.md` and `docs/images/sim/`, linked from README, LIVE-SIM and HANDOFF. Docs only, no version change.
- Screenshots come from the running simulator at `9dc711a` in Chromium (iPhone 15 emulation for the phone page), with a CC0 cat photo pasted into a drawn room as the fake camera. The QR code and link are covered and the test camera's file name is replaced. The calibrate, play, Parrot camera and mark steps were run in that session.
- First iPhone run on Andrey's laptop, read from the simulator's state: 330 pictures, RT-DETR about 132 ms, 47.5 % of readings older than 0.25 s near the end of the video, play and Parrot camera off, one mark (correct, 0.92, estimated 1.18 m).

## 2026-12-22 UTC — live simulator: automatic iPhone recording, player, reruns

- Task: Andrey asked for versions on both screens, automatic recording of iPhone video that is deleted the next day unless kept, the lowest iPhone camera settings while in use, results saved with the video, a list with counts and best pictures, a larger player with timeline and exact scrubbing, reruns with other models and a comparison. Branch `claude/project-thread-z44npn` from main `b91ad0f`. Cloud Linux container, Python 3.13.18, Node 22, Chromium via Playwright. No robot, iPhone, laptop or live cat contact.
- Added `ui/src/sim/player.ts`, `player-model.ts`, `ui/test/sim-player.test.ts`. Changed `sim_recordings.py` (automatic parts, summaries, stored reruns), `sim_replay.py` (`rerun`, following the iPhone, detail for the player), `live_sim.py` (log and boxes in the trace, versions, picture and detail requests, phone stop), `parrot_camera.to_source`, the phone page and the recordings list. The comparison on the page is replaced by reruns; `sim_replay compare` stays on the command line. Detector, tracker, play logic and gate are unchanged. UI 0.7.0 -> 0.8.0, Python package 0.12.0 -> 0.13.0.
- Decisions: a recording that started by itself expires after 1 day even when the simulator marked it as unusual. The phone page asks for 640x480 at 15 fps, which a web page may do for its own use of the camera; it cannot change the iPhone's Camera settings.
- Commands and results: `python -m unittest <modules>`, all test modules in four parallel groups, ran 329, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. `cd ui && npm run typecheck` OK, `npm test` 64 pass.
- Browser run with an emulated iPhone 13 and a cat clip as its camera: recording started and stopped with the phone's camera, 34 s gave 512 pictures and 22 MB; a YOLOX-Nano rerun of all of them took 16 s and found the cat in 81 % of pictures, RT-DETR live in 87 % of the 141 it analysed. Stepping, scrubbing, playing, cancelling and deleting a rerun, keeping and replaying worked. A recording made by 0.12.0 opened; that run exposed a crash after keeping such a recording, fixed and covered by a test.
- Limitations: not tried on a real iPhone or on Windows by hand. Which formats Safari offers is unknown until the phone page shows them. No frame-level ground truth, so a comparison shows where models differ, not which is right.

## 2026-12-22 UTC — simulator player: review findings, shared tools, Windows fix
- Task: Andrey asked to use the libraries in the shared tools repo and any helpful skills for the simulator enhancements above (same branch and versions, UI 0.8.0, package 0.13.0).
- Shared repo a-tsygankov/tools at 959078f, read only. Used: pwa-reference version check (`ui/src/sim/version.ts` on the existing `ui/src/update.ts`), ui-audit and ui-testing (`ui/tools/sim-audit-check.mjs`), ui-motion budget (scrubbing without animation), release-engineering, and its proposal for this repo to replay the robot's path from traces (view from above in the player). Not used, no need here: Three.js, Blender, Remotion, HyperFrames, Motion Canvas, Manim, Motion, Anime.js, GSAP, Lottie, Konva.
- New dev dependency, tests only: axe-core 4.14.1 from npm, https://github.com/dequelabs/axe-core tag v4.14.1, MPL-2.0. Not shipped with the pages.
- Windows CI on b0a553c failed in `test_a_cancelled_rerun_leaves_nothing` (PermissionError, the picture file was still open after a cancelled rerun). Pictures are now closed explicitly.
- Fixed after code review: "Keep all of it" ended a recording whose finished parts were deleted; a part did not know what the robot was already doing when it began; automatic recording restarted after a lost connection although the owner had stopped it (the phone page now sends when its camera started); reruns ignored settings changed while recording; in the player, keys after opening and after Show or Delete, far cats in the view from above, errors on opening, the end of a rerun while closed, the Pause label, and event positions of a grown recording.
- Colours of the two results and the tracker (#00a888, #e76624, #9887ef) pass a colour-blindness check on the dark background; the earlier green and orange did not. Results also differ by label, row and dashed line.
- Commands and results: `python -m unittest <modules>`, all test modules in four parallel groups, ran 331, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. In `ui`: `npm run typecheck` clean, `npm test` 65 passed. `node ui/tools/sim-audit-check.mjs` all passed. Guide screenshots made again from a cat clip with an emulated iPhone. Not tried: a real iPhone, Windows by hand.

## 2026-12-22 UTC — misplaced boxes in recordings made before 0.13.0
- Task: Andrey asked why the green box in the player was beside the cat. Package 0.13.1.
- Evidence, read only on his laptop, in a portrait iPhone recording made by 0.12.0 with the Parrot camera on: the stored box covered 0.62 to 0.76 of the width, RT-DETR run directly on the original picture 0.73 to 1.00. Overlap 7 %, after conversion 94 %. In a recording without the Parrot camera all 29 found results matched.
- Cause: 0.12.0 stored boxes as places on the 640x480 Parrot picture and the 0.13.0 player draws them on the original one. 0.13.0 stores converted boxes. Model, timing and rotation were ruled out. Play and distance used the box on the picture it was found in, so they were not affected.
- Fix: `Library.trace` converts old live results while reading. The files are not changed.
- Limitation: a new recording from a real iPhone with the Parrot camera on has not been compared yet.
- Commands and results: `python -m unittest <modules>`, all test modules in four parallel groups, ran 332. Two errors, both in the tests: an incomplete line in the new test, and `test_iphone_is_recorded_by_itself_for_a_day` could stop a recording before its first picture. After correcting them `tests.test_sim_recordings` ran 30, OK, and the second one alone three more times, OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. UI type check clean, no UI change.

## 2026-12-22 UTC — simulator: why was the cat missed
- Task: Andrey asked for a "Why?" button after asking whether the models can say why a cat was not recognised. UI 0.9.0, package 0.14.0. No new dependency, nothing leaves the computer.
- Added `tiri_parrot/sim_why.py` (one picture for all three models; the misses of a whole result, stored as `why-<run>.json` per part), `ui/src/sim/why.ts`, `/api/why`, `/api/why-all`, tests `tests/test_sim_why.py`. The Windows simulator job runs them with OpenCV.
- `detectors_cv.py`: YOLOX and RT-DETR share `CocoDetector`, which also offers `candidates()` (cats from 5 %, other classes from 25 %). On 12 pictures the normal results of all three models are identical to before.
- Tried on one cat photo made dark, small, blurred, turned and cut off: RT-DETR and YOLOX got the expected reason for dark, small, cut off and upside down. Blur was not recognised as such (reasons "confused" or "just under the limit"). Turning the picture sometimes raises the confidence by chance, so a turn must gain 25 points and the others 15.
- Limits: the reason is a judgement from signs. The limits are estimates, not tuned on Tiri. A cat that no model noticed is not counted as missed. Covering parts of the picture to see where a model looked was left out.
- Browser run on a recording with a cat clip: one picture 2.8 s, a 31 s recording (124 pictures without a find, 40 misses tried again) 29 s on 4 cloud cores.
- Commands and results: `python -m unittest <modules>`, all test modules in four parallel groups, ran 341, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. In `ui`: `npm run typecheck` clean, `npm test` 67 passed, `node ui/tools/sim-audit-check.mjs` all passed.

## 2026-12-22 UTC — simulator page in tabs
- Task: Andrey asked to move recordings and the player to a separate tab and to check the other features as well. UI 0.10.0, Python unchanged, no new dependency.
- Tabs: Live (camera, robot, decision, gate, last minute), Recognition (the same camera picture, model, camera values, distance scale, Parrot details, and a hidden place `#recognition-rules` for the coming rules), Recordings (list, player, comparison, "Why?"), Settings (game, sound, microphone, recording limits). Headline, Play/Stop, recording and replay signs are in the header on every tab.
- New `ui/src/sim/tabs.ts`: the address names the tab and the open recording (`#recordings/<id>`), so Back and reloading work. The player is part of the page instead of a dialog, which used to cover Stop.
- Camera source folds away when the first picture arrives. The Recordings tab shows the progress of a rerun.
- Fixed: the parts of a recording were drawn too tall in the list, because a style of the "Why?" panel (0.9.0) also matched them.
- Commands and results: `python -m unittest <modules>`, all test modules in four parallel groups, ran 341, OK (1 skipped). `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. In `ui`: `npm run typecheck` clean, `npm test` 70 passed, `node ui/tools/sim-audit-check.mjs` 140 checks passed. Browser trial with real models, a laptop camera fed from a clip and an emulated iPhone: pictures kept arriving while Recordings was open. Not tried: a real iPhone, Windows by hand.

## 2026-12-22 UTC — pluggable recognition rules
- Task: Andrey asked for recognition logic that can be plugged, tried in the simulator, reused by the robot, with settings that can be saved, loaded and replayed on old data. UI 0.11.0, package 0.15.0. No new dependency.
- New `plugins.py` (parts, settings, saved sets), `recognition.py` (five rules, `RuledEstimator`), `docs/RECOGNITION.md`, `tests/test_recognition.py`, the panel `ui/src/sim/recognition-rules.ts`, "Try other recognition rules" in the player, `sim_replay rules`, `video analyze --rules`, `eval_real_clips.py --rules`.
- Default is the fixed 60 %. New status `likely` for a cat that only a rule lets count: still, 5 s at most, cannot arm or rearm (`play.py`, `perception.py`; optional field `rule`, schema stays 1).
- Recordings now also store brightness, other things in the picture and the verdict. Judging the stored finds again with the recorded rules gives the same as running the model again (test, and 0 of 159 lines differ on a real rerun). Live results of older recordings differ in a few lines (2 of 70, 5 of 74, 4 of 33), probably from rounded boxes and history before the recording.
- Found while testing: a weak picture replaced the clear one in memory because the tracker was still sure, so "90 % then 40 %" covered only one picture. Only pictures clear by themselves are remembered now. Judging again can end between two states of the page, so reruns now carry a number.
- Measurements are in RECOGNITION.md. The numbers are first guesses, not tuned on Tiri. Not tried: a real iPhone, Windows by hand.
- Commands and results: `python -m unittest <modules>`, all test modules in three parallel groups, ran 371 (1 skipped), one failure: `test_sigterm_stops_cleanly` while video evaluations kept the container busy. It failed the same way on main then and passed once the load was gone, so it is a race in the test or in starting the server, not this change. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `python -m tiri_parrot.play_sim --all --check` exit 0. In `ui`: `npm run typecheck` clean, `npm test` 76 passed, `node ui/tools/sim-audit-check.mjs` 150 checks passed.

## 2026-12-22 UTC — a new find waits for the next picture
- Task: Andrey suggested confirming or rejecting wrong "sure" finds with the next picture. UI 0.12.0, package 0.16.0. No new dependency. Off by default.
- New rule `next_picture` and a second question a rule can answer, `confirmed(look)`. Until it agrees the cat is `likely`, so the robot stands still. New sets "Fixed 60 %, confirmed" and "Flexible, confirmed"; the old two are unchanged.
- A new cat must be confirmed once, for as long as the tracker follows it. A picture in which the model itself is under the limit waits too, because the 3 wrong "sure" pictures in Andrey's recordings were 31 to 37 % finds that tracking had lifted over 60 %. Share of sure pictures: cats 76 -> 70 % as filmed, 49 -> 44 % in dim evening, dim zoo film 24 -> 16 %.
- Recordings count which waiting finds later pictures confirmed (`confirmed`, `unconfirmed`). "Not confirmed" is not called wrong, since a cat can hide.
- Known limit, with a test: a false find that stays in place passes.
- Commands and results: `python -m unittest <modules>`, all test modules in three parallel groups, ran 375 (1 skipped), one failure in a new test that expected the wrong thing; corrected, `tests.test_recognition` then ran 34, OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `play_sim --all --check` exit 0. In `ui`: `npm run typecheck` clean, `npm test` 77 passed. `sim-audit-check.mjs` found 7 px of sideways scrolling from a long set name; menus are now limited to the page width and all 150 checks passed.

## 2026-12-22 UTC — recognition rules tried per model
- Task: Andrey asked for unsupervised trials of dynamic thresholds per model (timings, rules, combinations) with enough tracing to analyse them. UI 0.13.0, package 0.17.0. No new dependency. "Fixed 60 %" stays the default.
- New rules `on_average`, `lower_limit`, `poor_light`, `tracking`; careful rules set the least that is needed even under 60 %. Verdicts store what each rule asked for, before and after, and the facts used. Player shows the trace and a list of changes; `sim_replay trace` writes a table. `scripts/rule_lab.py` scores, searches, picks and traces.
- Finding: tracking is itself a dynamic threshold (45 % twice is 62 %). Letting tracks start only from 60 % and counting repeated weak finds as likely was better for all three models on films kept aside. New sets "Averaged, sensitive (YOLOX)" and "Averaged, strict (RT-DETR)". Numbers, limits and the search that did not hold up for RT-DETR are in RECOGNITION.md.
- Footage, finds and per-film results are not in the repository. Not tried: Andrey's recordings with the new sets (laptop offline), a real iPhone, Windows by hand, any robot.
- Commands and results: `python -m unittest <modules>`, all test modules in three parallel groups, ran 383 (1 skipped), one failure: `test_http_commands`, which depends on timing. It failed 3 of 20 times on main and 2 of 20 here, so the test now accepts either of the two pictures; it then passed 20 of 20. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `play_sim --all --check` exit 0. In `ui`: `npm run typecheck` clean, `npm test` 78 passed, `sim-audit-check.mjs` all passed.

## 2026-12-22 UTC — hardest pictures judged by a person
- Task: Andrey asked for a page with the pictures that are hardest for the models, to say whether they see the cat, with confidence and current threshold per model and setting, stored for later adjustments. Script, test and docs only; no version bump.
- New `scripts/hard_pictures.py` (`find`, `build`), `tests/test_hard_pictures.py`, a section in RECOGNITION.md. The page and pictures are outside the repository.
- Source: COCO val2017 photos under CC BY, BY-SA, BY-NC, BY-NC-SA or without known restrictions; no photo with a labelled person. The Hugging Face cat clips have no licence and were not used.
- Finding while choosing: in simulated dim light both YOLOX models often report nothing even for a large, clear cat; RT-DETR gives 20 to 50 %. Dogs, bears and a toy get a sure cat from all three.
- Limitations: no picture of Tiri or from the robot; the answers are not in yet, so no setting was changed. Running a model again changed some values of other things by 0.001, no cat confidence.
- Commands and results: `python -m unittest <modules>`, all test modules in three parallel groups, ran 388 (1 skipped), OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. Page tried in Chromium at 390 px and 1280 px with a stand-in for its store, not on a real iPhone.
- Next: read the answers and compare the settings with them; add models once they are chosen.

## 2026-12-23 UTC — RF-DETR on the page with the hardest pictures
- `hard_pictures.py build` reads an optional `models.json` (name, own limit, whether the model came later). The page shows RF-DETR Nano and Small and what each model says at its own limit. The 45 pictures and the results of the three older models are unchanged (compared).
- RF-DETR is not a detector of this repository yet; its finds came from the model search in another thread.
- Commands and results: `python -m unittest tests.test_hard_pictures` ran 5, OK. Page tried again in Chromium at 390 px and 1280 px.

## 2026-12-23 UTC — Andrey's answers on the 45 hardest pictures
- 22 cat, 19 no cat, 4 not sure; the page's report and a separate count from the stored answers agree. Table and conclusions in RECOGNITION.md. Docs only; no rule, limit or default changed.

## 2026-12-23 UTC — RF-DETR Nano, its rules, and Intel graphics

- Task: the owner approved adding RF-DETR Nano to the simulator, trying two ideas with it (keep the picture's shape, Intel graphics through OpenVINO) and testing ESPDet-Pico Cat on the same pictures. YOLO26n was left out (AGPL-3.0).
- Source: https://huggingface.co/onnx-community/rfdetr_nano-ONNX revision `eae21cee0687a91bcf9fa071605c48d7705d2d91`, `onnx/model.onnx`, sha256 `9cbac6b11ce34a03034e4d5a24cfac5f18632fd6761d1311dd640232088d7fee`, Apache-2.0. ESPDet: https://github.com/espressif/esp-detection commit `28de5902`, AGPL-3.0, tested only, nothing copied.
- Changes: `RfDetrDetector`, `make_detector` and `IntelGraphicsSession` in `detectors_cv.py`; the model in the simulator, `video`, the scripts and the page; rule set "Averaged, short (RF-DETR Nano)"; `run-sim.ps1 -IntelGraphics`; UI 0.14.0, package 0.18.0. Defaults unchanged.
- Results: in RECOGNITION.md ("RF-DETR Nano") and VIDEO.md ("Intel graphics"). Shape kept: no gain. ESPDet: takes 41 to 49 % of the dogs for a sure cat. Intel graphics on the laptop: 60 to 44 ms for RF-DETR Nano and 103 to 52 ms for RT-DETR at full precision.
- Commands: `python scripts/rule_lab.py search FOLDER --model rfdetr-nano --tries 200`, then `pick`; films and scores are kept outside the repository. A first search was dropped: 3 pictures of clips where the reference was unsure had counted as a whole kind of film.
- Tests: `python -m unittest <modules>`, all modules in three parallel groups, 392 ran (1 skipped), OK. `npm run typecheck`, `npm test` (78 passed) and `node ui/tools/sim-audit-check.mjs` passed. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`. `test_sigterm_stops_cleanly` failed twice earlier here, and once on unchanged `main`, when the signal came right after the start; it passed in the last run and was not touched.
- Laptop check of commit `1321efc` in a temporary clone: `run-sim.ps1 -IntelGraphics -SetupOnly` ended with "Ready.", both models ran on the Iris Xe with the same confidences as on the processor, and the simulator loaded RF-DETR Nano there. No camera pictures were sent. Speed was disturbed by another program on the same graphics.
- Limitations: public photos and clips with imitated robot quality, not the robot's camera and not Tiri. Half precision on Intel graphics (31 ms) is not used, because it moved one confidence by 1.7 points.
- Next: run it on the owner's recordings, then decide on the default model.

## 2026-12-23 UTC — RF-DETR Nano tried at home and made the start model

- Task: after "merge" and "yes" from the owner, the laptop was updated to `a387b45` and restarted, and both models ran again on the owner's 4 recordings with `python -m tiri_parrot.sim_replay rerun <id> <model>` and `rules <id> <set> --run <run>`. The pictures were judged on the laptop and stayed there.
- Outcome: RF-DETR Nano with its own rules found 101 of 131 cats with no false one, RT-DETR at the fixed 60 % found 79 with 3 false. The "Averaged" sets did not help RT-DETR there. Table in RECOGNITION.md. The owner then chose RF-DETR Nano with its own rules as the start setting.
- Change: `live_sim` starts with `rfdetr-nano` and "Averaged, short (RF-DETR Nano)" and changes the rules with the model, unless the user chose a set. Replays, command line tools and robot code keep their defaults. Package 0.19.0.
- Tests: `python -m unittest <modules>`, all modules in three parallel groups, 393 ran (1 skipped), OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.
- Limitations: 29 seconds of one evening. It still misses the cat when only the top of the head shows.
- Next: more recordings in other light.

## 2026-12-23 UTC — start rules were not switched on

- Bug in package 0.19.0, seen on the laptop right after the restart: the model was RF-DETR Nano, but all rules were off. `live_sim.main()` did not pass `use_own_rules=True`; the test had set it itself. Until the fix the set was switched on by hand.
- Fix: `main()` passes it, and a test now goes through `main()`; it failed before the fix. Package 0.19.1.
- Tests: `python -m unittest <modules>`, all modules in three parallel groups, 394 ran (1 skipped), OK. Started `python -m tiri_parrot.live_sim --detector rfdetr-nano` and read its state: `rule_on_average` and `rule_tracking` on. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.

## 2026-12-23 UTC — the robot's camera as a source in the simulator

- Task: Andrey asked to add the running robot to the simulator as a video source. Read as: its camera only; the robot on the screen stays virtual. UI 0.15.0, package 0.20.0. No new dependency.
- Change: `robot_camera.py` (connection thread, status, retry) and "Parrot robot" on the page. `CameraLink.send` refuses everything but pongs, acknowledgments and VideoEnable. `UdpLink` takes an optional `receive_port`; the camera always uses 43210, because a robot may go on sending to the port of an earlier session (first robot session above). The robot's lens values are kept apart from the other cameras'.
- Tests: `python -m unittest <modules>`, all modules in three groups, 406 ran (1 skipped), OK. In `ui`: `npm run typecheck` clean, `npm test` 79 passed, `node ui/tools/sim-audit-check.mjs` 155 checks passed. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.
- Tried in Chromium with the fake robot over real sockets on one computer, 640 x 480 at 15 a second and YOLOX-Nano: connect, play, record, reload, 5 s of silence, connect again, change the camera. The fake robot received 0 wheel commands.
- Limitations: no real robot was contacted. Whether the stock firmware sends pictures to this code, their size, rate and the battery drain are unknown.
- Next: with the robot charged and on its stand, press Connect and record a minute.

## 2026-12-23 UTC — first tries with the real robot's camera

- Andrey switched the robot on; adapter in the laptop (`Wi-Fi 2`, 192.168.2.2). `robot_camera.py` connected, battery 80 %, `VideoEnableChanged` 0 (enabled), but no fragment on buffer 125. Discovery reply: `arstream_fragment_size` 65000, `arstream_fragment_maximum_number` 4, `c2d_port` 54321.
- Five captures of 15 s with a throwaway script, all without a fragment: VideoEnable acknowledged on buffer 11; Sumo Pilot's off and on again; unacknowledged on buffer 10 as node-sumo does; the same with `d2c_port` as text; and, with Andrey's yes and the robot on its stand, zero PCMD (speed 0, turn 0) every 50 ms with AllSettings, date and time. No speed event. No IP fragments reached Windows.
- Battery 80 to 56 % in 12 minutes. Cause unknown; the robot's camera or its software is suspected. Next: power-cycle, then the Parrot app as a cross-check.

## 2026-12-23 UTC — sim.cmd

- Task: Andrey asked for a simple script to rebuild the simulator. `sim.cmd` in the project folder calls `run-sim.ps1` with the new `-Update` and `-Restart`: newest main (fast-forward only), rebuild, stop the simulator started from this folder unless it records, start with the iPhone page on the first free port from 8770.
- Scripts and docs only, no version bump. CI starts `sim.cmd` twice on Windows and checks that the second replaces the first.

## 2026-12-23 UTC — popup hints in the simulator

- Task: Andrey asked for popup hints on all controls, settings, options, table headers and some values, written with his English and Russian text skills. Read as: the simulator page on the laptop, hints in both languages, buttons and labels stay English. UI 0.16.0, no new dependency.
- Change: `ui/src/sim/hints-text.ts` (words), `ui/src/sim/hints.ts` (popup), `data-hint` in the page. Language and "No hints" on the Settings tab, stored in the browser. The browser's own tooltips in the player are gone; their keys are in the hints.
- A test fails when a control in `ui/sim/index.html`, a recognition rule, one of its numbers, a built-in set or a comparison row has no hint.
- Tests: in `ui`, `npm run typecheck` clean, `npm test` 85 passed, `node tools/sim-audit-check.mjs` 280 checks passed (56 at each of 5 sizes, with mouse, Tab key and simulated touch). `python -m unittest discover -s tests` ran 406 (2 skipped), OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.
- Limitations: Chromium only, touch is simulated. Without a mouse or a touch screen only controls have hints, not words. The iPhone page has none; its two controls are explained on screen.
- CI: "sim.cmd starts the simulator, and again in place of the first" failed once on this branch with "the first simulator still runs", although the second one already had port 8770. The check looked for the process number alone, which Windows gives to new programs; that this happened is likely, not proven. It now holds on to the first process and asks whether that one has ended.

## 2026-12-28 UTC — bigger battery and ESP32 camera, first parts

- Task: Andrey asked for all pictures and drawings of the robot, then printable parts for a much bigger battery in place of the Parrot packs and for a Seeed XIAO ESP32S3 Sense as control center and camera, powered by the same battery. Weight is fine, no jumps.
- Sources: FCC photos (first pages), the All About Circuits teardown, Seeed's STEP model and Andrey's photos of 2026-12-20; findings and links in `hardware/power-camera/README.md`. No pictures or models of others were added to the repository.
- Change: `hardware/power-camera` 0.1.0 (camera case, 18650 tray and lid, bay plug) with 3MF, STEP and previews.
- Commands (Linux, Python 3.13, CadQuery 2.8.0): `python hardware/power-camera/power_camera.py --board <Seeed STEP>` reported no overlap between the parts, the cell, the board, the wheels at 188 and 143 mm, and the wheel guards. `python -m unittest discover -s tests` ran 406 (30 skipped), OK. `python -m tiri_parrot.demo` ended `5.0s distance=1.5m speed=0.00m/s latched`.
- Limitations: nothing printed. The bay's contacts, the opening above the pack and the place on the robot are estimates from photos. The third battery contact is unknown. No firmware for the ESP32.
- Next: Andrey measures the pack and the opening; then the plug, the wiring and the firmware.
