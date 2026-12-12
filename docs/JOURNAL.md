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

## 2026-12-12 04:40 UTC — offline CI workflow

- Owner asked for CI. Branch claude/project-thread-jrkteb adds .github/workflows/ci.yml: matrix ubuntu-latest and windows-latest × Python 3.11 and 3.13, read-only token, 10 minute timeout. Steps: `python -m unittest discover -s tests -v`; `python -m tiri_parrot.demo` with a check that the last line is `speed=0.00m/s ... latched`; on Windows only, `powershell.exe -NoProfile -File tests/bench-wifi-name.ps1` (all network, adapter and python calls mocked in the test). No live diagnostics, no robot contact.
- Linux cloud container, Python 3.13.18: `python3 -m unittest discover -s tests` ran 29 in 2.021s, OK (skipped=1, Windows junction). `python3 -m tiri_parrot.demo` returned 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0s, ending latched. Ran the workflow's demo-check script locally with bash -eo pipefail; it passed. Windows and Python 3.11 results come from the first hosted CI run (recorded in the PR).
- Fixed the HANDOFF line that still called codex/firmware-version-evidence a local branch; it merged as PR #13 at 63aa62f. Next: confirm all four CI jobs pass, then rely on them as a pre-merge check.

## 2026-12-12 05:00 UTC — M2 bench driver and stop-latency harness in simulation

- Owner asked for the M2 bench driver in simulation, with no robot available (last reading 8 % battery). Branch claude/project-thread-1pq5kq from 63aa62f. Cloud container, Linux 6.18.44, Python 3.13.18. No robot, adapter or Windows host was used.
- Protocol identifiers came from `git ls-remote https://github.com/Parrot-Developers/arsdk-xml` (legacy-branch 6faa46898d94fa207fd1b039643d356d14b7db42, BSD-3-Clause, Parrot 2014) and `jpsumo.xml` there. The file gives PCMD as project 3, class 0, cmd 0, NON_ACK, flag u8/speed i8/turn i8, and SpeedChanged as 3/1/2 with speed i8 and realSpeed i16. node-sumo c619bd6 `lib/sumo.js` and `lib/constants.js` (MIT) gave buffer 10 for NON_ACK, ping/pong on buffers 0/1 and a 25 ms send period that is commented out. node-sumo encodes `flag || 1`, so its zero frames carry flag 1. No upstream code vendored.
- Change: extracted `core.SafetyArbiter`; Simulator delegates to it, with its 29 existing tests unchanged and passing. Added `bench.py` (PCMD-only encoder capped at ±10, `BenchGate`, `BenchDriver`, `UdpLink`, CLI), `fake_robot.py` (FakeSumo, virtual clock, loopback TCP/UDP server) and `stop_harness.py` (explicit-stop, link-drop, process-kill; simulation, loopback, live-process-kill). Tests in tests/test_bench.py and tests/test_stop_harness.py.
- `python -m unittest discover -s tests -v`: 63 tests in 5.544 s, OK (one symlink skip). A loopback test failed once in 5 repeats because the fake's thread had not yet counted the last datagram. The test now waits up to 2 s. After that, 15 consecutive runs of the two new test modules passed.
- `python -m tiri_parrot.demo`: 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0 s, ending latched (unchanged).
- `python -m tiri_parrot.bench`: simulation, 41 frames, 0 nonzero, final reason script-complete. With `--allow-tiny-motion --wheels-off-floor`, the run had 76 frames, 13 nonzero, and the same final reason.
- `python -m tiri_parrot.stop_harness` (virtual time, fake robot, 0.1 s spin-down): explicit stop 0.1 s for both hypotheses. Link-drop and process-kill gave 0.35 s with a 0.3 s watchdog and never stopped with no watchdog. `--loopback` (real sockets, child killed with exit code -9): 0.101/0.351/0.35 s with the watchdog, and with no watchdog 0.1 s for explicit stop and never otherwise. These numbers describe the fake robot's assumed watchdog and spin-down, not the Jumping Sumo.
- `git diff --check` passed. CI is being added in a separate PR, so none is included here. Windows was not run in this session.
- Limitations: no frame has reached the physical robot. Firmware watchdog, real stop latency, SpeedChanged reporting and whether a second controller session is accepted after a kill are all unknown. Link-drop on hardware is a manual step.
- Next: Windows run of the suite. After charging and the settings-only read, run the zero-only live session on a stand with the cat absent, then one pulse script, then `--live-process-kill`, and record the results here.

## 2026-12-12 05:00 UTC — prey play logic in simulation

- Owner asked for the prey behaviors (retreat, pause, freeze, caught) as a state machine in the simulator with the safety arbiter as the final gate, and for cat input as an abstract interface for the parallel video pipeline. Branch claude/project-thread-plzex7 from e85abf5. Cloud container, Linux, Python 3.13.18 and 3.11. No robot, adapter, camera or Windows host was used.
- Added `perception.py` (CatObservation schema 1, CatPerception protocol, fail-closed `classify`), `play.py` (PreyBehavior with states idle/invite/observe/retreat/pause/freeze/caught/cooldown/ended/fault, PlayGate, PlaySession, Decision schema 1), `play_sim.py`, tests/test_play.py and docs/PLAY.md. The gate reuses `core.SafetyArbiter` unchanged and latches on unknown cat, catch envelope (0.8 m), speed above 0.15 m/s, continuous motion over 0.8 s, motion with no cat, motion on a blocked path and malformed path flags. Front-camera absence counts as unknown, after a note from the video thread that the front camera sees only a forward cone. CI gains a `play_sim --all --check` step.
- `python3 -m unittest discover -s tests -v`: 93 tests in 5.896 s, OK (skipped=1, Windows junction). The same suite under `python3.11` gave 93 tests, OK (skipped=1). `python3 -m unittest tests.test_play` was repeated 3 times, all OK.
- `python3 -m tiri_parrot.demo`: 0.15/0/0.15/0/0 m/s at 0.0/0.5/4.0/4.2/5.0 s, ending latched (unchanged).
- `python3 -m tiri_parrot.play_sim --all --check`: rc 0. Final states: nominal, session-expiration and disengage ended (session-ended); near-cat and blocked-path caught (catch-envelope); stale-camera fault (stale-observation); occlusion and low-confidence fault (unknown-cat); lost-connection, owner-release and battery-low fault (interlock); emergency-stop fault (emergency-stop). Nominal seed 1 showed invite wiggles from 2.3 s, retreat bursts at 17.15 s and 26.10 s, pauses, freeze at 27.60 s, caught at 28.95 s, owner rearm at 40.0 s, disengage cooldown at 62.10 s and ended at 65.10 s. Tests check invariants for seeds 1–5 in every scenario and identical decisions for the same seed.
- Limitations: scripted 1-D cat, no turning or bearing-based path choice, illustrative distances and speeds. m/s is not calibrated to PCMD percent. Not connected to bench.py. Not safety certification.
- Next: once the video pipeline lands, replay its recorded CatObservation JSONL through PlaySession. Swap the control app server adapter to PlaySession. Calibrate speed and stopping distance on the bench before any wiring to the driver.

## 2026-12-12 05:05 UTC — M3 control app, first version (simulation only)

- Owner asked for the control app design and a first build (with prey logic and video analysis in parallel threads). Branch claude/project-thread-72lfgp from e85abf5. Cloud container, Linux, Python 3.13.18, Node 22.23.5, TypeScript 7.0.2. No robot, adapter or Windows host used.
- Added docs/CONTROL-APP.md (screen spec, safety rules, REST and WebSocket contract, Status/Event schema 1, integration points). Behavior states and stop causes follow play.py from PR 16 (docs/PLAY.md); the video contract was agreed with the video thread (in-process VideoHub, MJPEG URL, detection messages).
- Added `tiri_parrot/control_server.py`: ThreadingHTTPServer, hand-written RFC 6455 WebSocket, 50 ms control tick through core.Simulator (SafetyArbiter), seeded SimWorld (battery drain, cat random walk, speed lag), injected faults, preflight wait for the deadman (10 s), deadman heartbeat (300 ms max age), static UI serving with a STOP-only fallback page when the UI is not built. Binds 127.0.0.1; any other host prints a no-TLS warning. Cross-origin WebSocket upgrades get 403.
- Added `ui/` (TypeScript, no runtime deps): STOP (click, Space, Escape; WebSocket plus REST), hold-to-play, session controls, safety, behavior, robot, video placeholder with detection overlay, event log, simulator fault toggles. Token comes from the URL fragment and is kept in session storage.
- `python -m unittest discover -s tests -v`: 81 tests in 8.556 s, OK (one symlink skip); 18 new in tests/test_control_server.py, including real loopback HTTP and WebSocket cases. The control server module passed 5 more repeated runs. `python -m tiri_parrot.demo` still ends `5.0s distance=1.5m speed=0.00m/s latched`.
- `cd ui && npm ci && npm run typecheck && npm test && npm run build`: typecheck clean, 13 node tests pass, build OK. CI gains a `ui` job running the same on ubuntu-latest, Node 22.
- Headless Chromium against `python -m tiri_parrot.control_server --port 8790 --token tok`: arming plus held deadman gave ARMED and Watching/Retreating; releasing showed STOPPED (latched) with the interlock reason; the tokenless phone-width page had Arm and hold-to-play disabled and STOP enabled. No console errors.
- Limitations: simulator only; no TLS, no accounts, events not persisted; Windows not run in this session (CI covers the Python side); behavior adapter still wraps core.Simulator, so `caught` and rearm are not reachable yet.
- Next: after PR 16 and the video PR merge, swap the adapter to play.py and serve the video hub; then the HA bridge implementing the same contract against bench.py with the robot on a stand.
