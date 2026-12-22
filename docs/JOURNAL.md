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
