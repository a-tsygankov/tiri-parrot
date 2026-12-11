# Audio and acoustic interaction
Decision approved by owner 2026-12-11 UTC. Native audio first; optional ESP32 extension for microphone, custom speaker if needed, and proximity sensors. No hardware purchase or modification authorized by this design decision.
## Evidence and unknowns
- Original black/red Jumping Sumo likely 2014 model; confirm label and firmware. Its manual documents volume and personality: https://www.manualslib.com/manual/903958/Parrot-Jumping-Sumo.html?page=11
- Original speaker is documented: https://www.bhphotovideo.com/c/product/1105531-REG/parrot_pf724001_jumping_sumo_drone_black.html . No verified original microphone or arbitrary playback; do not infer capabilities from Jumping Night/Race.
- C# library exposes Set Volume and AudioTheme: https://github.com/CoyoteProd/libsumo.net . SDK https://developer.parrot.com/docs/bebop/index.html covers multiple models, so filter commands by product/firmware.
- Vendor firmware v1.99 listed at https://www.parrot.com/en/support/documentation/jumping . Offline extraction candidates: https://github.com/B1y0nd/ParrotExtraction and https://github.com/InfectedPacket/vulture . Modern community shell/FTP experiments: https://github.com/GiannisTDM/parrot-lab . None proves custom playback.
## Work packages
A0 (parallel with M1): obtain stock firmware for exact model from vendor, record URL/version/SHA256, inspect offline in an isolated sandbox; pin extraction tool revision/license. Inventory audio assets, formats, codecs, executable names, references and command XML. Do not run untrusted extracted binaries on host or flash robot. If archive unavailable, report blocker.
A1 (bench, no cat): read-only inventory of owned robot via available documented service; record model/firmware, /proc/asound, /dev/snd and /dev/dsp if present, process names, installed playback utilities and sound asset locations. These are probes, not assumptions. No service restarts, persistent edits or firmware updates. Verify volume/theme settings; discover whether independent safe playback is possible without animation or movement. Test low-volume short WAV only if a supported path is established and owner approves bench test. Record latency, sound level, recovery and motor inactivity. If only built-in themes work, retain as limited backend.
A2: define AudioBackend capabilities (mute, set volume, play allowlisted clip, stop, record if available); mock backend and fixture tests; audio must default muted, never invoke animations or motor commands, respect session stop and cooldown. Use per-device calibrated volume; no ultrasonic tones or loud startle sounds. Playback cannot block safety loop.
A3: microphone source independent of robot, initially room microphone/siri-tiri. Publish debounced meow events with confidence, timestamp and source; no raw audio retained by default. Filter robot playback and motor noise; suppress self-triggering. User approval before each play session.
A4: optional Seeed XIAO ESP32-S3 Sense (onboard mic) plus MAX98357A I2S amplifier and compatible separate speaker if native playback fails. Evaluate pin conflicts, acoustic echo, power budget, mass, mounting, antenna and thermal constraints. Initially use separately protected supply on bench; do not tap old LiPo or connect amp to existing speaker until impedance, circuit and supply verified. Optional front/rear ToF sensors are supplemental, not a certified safety system. Prefer Wi-Fi to home LAN with local authenticated API and no direct motor authority. ESP32 development deferred until A0/A1 outcome or separate owner approval.
## Gameplay
- Acoustic hide-and-seek: stationary robot makes occasional quiet rustle from a safe hiding position.
- Creature voice: short randomized chirps or rustles, never continuous.
- Meow-response: classify meow through siri-tiri; respond quietly while stationary, or request supervised play.
- Remote voice: owner pushes to talk, volume limited; optional later.
- Adaptive audio: compare voluntary approaches, disengagement and owner annotations; never reward distress or increase loudness automatically.
## Acceptance
Offline tests for mute, clip allowlist, cooldown, stop cancellation, stale meow, self-echo suppression, unavailable audio backend. Bench tests separately: independent playback, actual latency, measured sound level, no unintended motion, stop on disconnect. No cat trials until existing physical safety gates and owner approval. Store no private recordings in public repo.

## A0 research update — 2026-12-11 UTC
- Vendor support page https://www.parrot.com/en/support/documentation/jumping links directly to https://www.parrot.com/files/s3fs-public/firmware/jpsumo_update.plf (1.99). Browser could not retrieve binary; curl in container returned error 6 (DNS resolution). No firmware file or SHA256 obtained; do not claim extraction.
- Exact firmware 1.99.0 OSS disclosure https://github.com/parrot-opensource/jumpingsumo-opensource lists Linux, BusyBox and LGPL alsa-lib. This is concrete evidence for ALSA user-space support, not evidence of an installed player, usable sound device or microphone. Source bundle is not a complete rootfs.
- Official SDK API https://developer.parrot.com/docs/bebop/index.html marks audio streaming state as supported by Jumping Sumo Evos. Original Sumo volume/theme supported per manual, https://robotika.cz/robots/lamia/en describes robot/insect/monster themes. Do not assume arbitrary native audio streaming.
- SDK release tag ARSDK3_version_3_13_1 explicitly supports original 1.99.0: https://github.com/Parrot-Developers/arsdk_manifests. Protocol docs https://developer.parrot.com/docs/SDK3/ARSDK_Protocols.pdf describe shared product families; don't equate shared features with command compatibility. Candidate discovery service _arsdk-0902._udp and direct MJPEG are corroborated by https://github.com/GiannisTDM/parrot-lab. No live handshake tested.
### Offline inventory CLI
On a network-enabled Linux machine from repo root, use a disposable unprivileged workspace:
```sh
mkdir -p local/firmware
curl --fail --location --output local/firmware/jpsumo_update.plf https://www.parrot.com/files/s3fs-public/firmware/jpsumo_update.plf
python -m tiri_parrot.firmware_inventory --archive local/firmware/jpsumo_update.plf > local/firmware/archive-report.json
# After separate sandboxed extraction with a reviewed/pinned tool:
python -m tiri_parrot.firmware_inventory --archive local/firmware/jpsumo_update.plf --root local/firmware/extracted > local/firmware/inventory.json
```
Inventory hashes archive, lists candidate audio assets, player filenames and ALSA files, reports WAV metadata, skips symlinks. It does not extract PLF, inspect ELF symbols, prove functionality, execute files, connect to robot or play anything. File names alone can be false positives. Use a quiescent extracted directory; not a security sandbox. Review output before sharing.
