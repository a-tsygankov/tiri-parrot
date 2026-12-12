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

## Extracted 1.99.0 image (2026-12-11 UTC)

The vendor link returned HTTP 404. The [pinned mirror](https://github.com/B1y0nd/ParrotExtraction/blob/781e8e7237e117cfcf027d0b87835b7045e2d87e/parrot/Jumping_Sumo/jpsumo_update.plf) supplied a 14,395,816-byte PLF with version fields 1, 99, 0. SHA-256 was `b22da1125a233000e194523308c4ef9b4a69cb1aa0bcd1d1c8a4d3a5913f188f`, matching the [second mirror’s Git LFS pointer](https://github.com/SteveClement/airborne-cargo-drone/blob/a8b5508cb80c68e07ffd80dd0f479e2431b91392/fw/jpsumo_update.plf). Vendor authenticity remains unverified. The extractor came from the first mirror at the same commit, with no repository license found. Firmware, extractor code and assets are excluded from distribution here.

| Static evidence | Finding |
| --- | --- |
| Filesystem extraction | 594 regular files, 85 directories, 318 links |
| `/media/audio/{robot,monster,insect}` | 29, 28 and 26 WAVs respectively. All 83 are mono 16-bit PCM. 81 use 8 kHz and two use 48 kHz. Examples include bell.wav and lowbattery.wav. |
| Native audio stack | init_sound references the Parrot AAI driver. The image contains snd-pcm.ko, libasound.so.2.0.0 and ALSA config. portaudio.so contains snd_pcm_open and Pa_OpenStream. |
| Stock playback | dragon-prog references /media/audio/, tala.xml and WAV names. tala.so references Pa_OpenStream. No aplay or tinyplay filename was found. |

The stock application has a plausible WAV-to-speaker path. No supported command to play an owner-supplied WAV independently of robot behavior was identified. Keep custom playback unavailable pending read-only bench confirmation of the device, PCM availability and ownership. Playback requires separate owner approval.

## Speaker route in the extracted configuration

In the 1.99.0 image, `/media/audio/tala.xml` (SHA-256 `024984920eb96c5f6869919660681c506a59b753fa9e4b84343f1b98f16a1a0d`) routes the virtual prompt output `VD_PROMPT16K_OUT` to `spk-16khz`, configuration 0. Its PortAudio provider specifies the AAI card, mono, 16-bit samples, 16 kHz and 32 frames per buffer. Tala declares software master volume. This identifies one configured prompt route. The WAV inventory describes source files, whose sample rates can differ from the output configuration. The two 48 kHz assets are insect/insect.wav and monster/monster.wav. Hardware routing, actual stream ownership and audible output remain unverified.

During a later supervised session, if an existing documented interface provides a text copy of the robot's `/proc/asound/pcm`, save it privately on the bench host. Run `python -m tiri_parrot.pcm_inventory local/pcm.txt` there. It reports the count of distinct listed PCM devices with playback and capture substreams and whether it recognized all supplied rows. The counts describe kernel registration at capture time. They cannot establish that the speaker works, that a device is free, or that the robot supports custom clips. An empty or incomplete listing leaves availability uncertain.

### Cross-checking the image version

The PLF version tuple, extracted `/version.txt`, and `ro.parrot.build.version` in extracted `/etc/build.prop` all report 1.99.0. To reproduce the filesystem check, run the following from the root of the **offline extracted image**:

```sh
cat version.txt
grep '^ro.parrot.build.version=' etc/build.prop
sha256sum version.txt etc/build.prop
```

| File | SHA-256 |
| --- | --- |
| version.txt | `386da02a89a536e65e92bcb0a8e6263d723ad93d276a4553afdc331071b1733a` |
| etc/build.prop | `21c4db5ae66b17f9b816db313f12eef6868ed505a57a739167df91b67248d37d` |

These values identify the mirrored image used for the audio inventory. Keep the owned robot's firmware field unknown until a device-side read supplies a version.
