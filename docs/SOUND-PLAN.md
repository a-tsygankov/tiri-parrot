# Sound plan: cat-tuned prey sounds

Status 2026-12-12 UTC: offline prototype only. Nothing here has played a sound near the robot or the cat. [AUDIO.md](AUDIO.md) remains the evidence record for the robot's own audio; this page covers which speaker to use, what the sounds are, and how play logic triggers them.

## What the sounds are

`python -m tiri_parrot.sounds --out local/sounds` writes 15 short WAVs (three variants of five kinds) and a `manifest.json` with duration, peak, RMS and SHA-256 per clip. Standard library only, seeded and deterministic.

| Kind | What it imitates | Length | Content |
|---|---|---|---|
| `chirp` | small bird call | 0.1–0.3 s | 1–3 sine sweeps, 2.5–6.5 kHz, some falling |
| `trill` | bird trill | 0.4–0.6 s | 5–9 tiny chirps about 50 ms apart |
| `squeak` | small rodent | 0.15–0.4 s | 4–6 kHz tone with 25–40 Hz vibrato, drooping pitch |
| `rustle` | something moving in leaves or paper | 0.3–0.9 s | band-passed noise (2.2–4.5 kHz) in random grains |
| `scurry` | tiny feet on a hard floor | 0.4–0.9 s | 4–9 short filtered ticks at irregular spacing |

Why these: cats hear roughly 48 Hz to 85 kHz and are most sensitive in the low-kHz to tens-of-kHz range ([Heffner and Heffner 1985](https://pubmed.ncbi.nlm.nih.gov/4066516/), [audiogram](https://www.utoledo.edu/al/psychology/research/psychobio/newaudiograms/cat2.html)). Small-prey sounds are short, high and irregular. All tonal content here stays between 1.5 and 7 kHz. That keeps it inside a sensitive band, audible to the owner, and playable through the robot's 16 kHz prompt route if that ever becomes available. Mouse calls are partly ultrasonic; we deliberately do not imitate that part (AUDIO.md: no ultrasonic tones).

Limits enforced in code and tests:

- Peak −20 dBFS by default; no option can exceed −12 dBFS.
- No clip is longer than 1.5 s. Nothing loops.
- Every sound fades in over at least 4 ms (no click, no sudden broadband onset). `check_clip` rejects a hard onset or an unfaded tail.
- 16 kHz mono 16-bit by default; 22.05/44.1/48 kHz on request, with the same content band.

dBFS is not loudness at the cat. Each speaker must be calibrated once: play `rustle-1.wav` at the chosen volume and measure at about 1 m with a phone SPL meter. A proposed target is 45–55 dB(A) at the cat's usual position, roughly quiet conversation, to be confirmed by the owner. Never raise volume automatically.

## How play logic triggers them

`tiri_parrot/sound_cues.py` has `SoundDirector.on_decision(decision)`, fed each `play.Decision` after the gate. It returns a `Cue` (`play` with a clip name, `stop`, or `none` with a reason) and calls an `AudioBackend`. Sound follows the prey state; it can never change motion.

| Prey state | Sound |
|---|---|
| `invite` | 50 % chance on entry, then about one every 12 s: chirp, trill or rustle |
| `observe` | rare (about one per 50 s): rustle or scurry |
| `retreat` | 60 % chance per burst: scurry or rustle |
| `pause` | no new sound; a clip from the burst may finish |
| `freeze`, `cooldown`, `idle`, `ended`, `fault` | silent; entering stops playback at once |
| `caught` | one soft squeak on entry, nothing after |

Global rules: muted until the owner unmutes; muting stops playback; at least 6 s between sounds and at most 6 per minute; only clips in the library allowlist; gain 0–1 applied to samples, never by raising mixer volume; a backend error mutes the director (fail quiet). The rules table cannot assign sound to a silent state; the constructor rejects it.

`python -m tiri_parrot.sound_cues` prints the cue timeline for a play_sim scenario. Nominal seed 1 gives three plays in 80 s: rustle at 17.15 s (retreat), scurry at 26.10 s (retreat), chirp at 41.35 s (invite after rearm), with stops at freeze, cooldown and end.

Backends: `NullBackend`, `MemoryBackend` (tests) and `AplayBackend` (non-blocking `aplay` child process on a Linux host; untested on the Home Assistant box). A Home Assistant `media_player` backend is a small follow-up once a route is chosen.

## Playback routes

| Route | Status | Latency | Control | Sound comes from | Cost / risk |
|---|---|---|---|---|---|
| A. Robot speaker, built-in themes | Volume and theme settings documented; read via `diagnostics --settings` | unknown | only stock sounds, triggered by stock behaviors (some tied to animations, which pet mode forbids) | the prey itself | none, but cannot play our clips |
| B. Robot speaker, custom WAV | Unverified. Firmware has ALSA and a 16 kHz prompt route, but no supported command to play an owner WAV | unknown | full if it works | the prey itself | needs device-side shell/FTP access: owner approval required (AGENTS.md); risk to the robot |
| C. Wired/USB speaker on the HA box, placed at the play area | Ready to try (`AplayBackend`) | ~50–150 ms | full: exact clip, gain, stop | a fixed point | ~$10–20 USB speaker; HA box must be near the play area or use a long cable |
| D. Smart speaker Home Assistant already controls | Ready to try via `media_player.play_media` | ~0.5–2 s, varies | clip and coarse volume; stop is slower; some speakers add a chime or duck | a fixed point | no new hardware if one exists |
| E. ESP32-S3 + I2S amp + small speaker (AUDIO.md A4) | Design only | ~50 ms | full, plus a microphone | on the robot or a fixed point | hardware build, mass and power on the robot; deferred |

## Recommendation

1. **Now: route C**, a small wired or USB speaker on the HA box, placed at the edge of the play area. It is the only route with predictable latency, exact gain and an immediate stop, all of which the silent-on-freeze rule needs. If the HA box is far from the play area, use **route D** for owner listening tests first (it needs no hardware), but not for play sessions, because its stop and latency are not reliable.
2. **In the next supervised bench session:** read the robot's volume and theme with `diagnostics --settings` and, only through an existing documented read-only source, whether a playback PCM is listed (AUDIO.md A1). This decides whether route B is worth an approval request.
3. **Later, only if localization matters** (the cat looks at the speaker instead of the prey): route B with owner approval, or route E as a separate hardware project.

## Next steps

- Owner: listen to the 15 clips on a normal speaker (no cat) and pick favorites or reject any.
- Decide whether the HA box can sit near the play area, or name the smart speaker HA controls.
- Add an HA `media_player` backend or run `AplayBackend` on the box; calibrate the level once with an SPL meter.
- Wire `SoundDirector` into the control server behind a mute toggle that defaults on.
- Any first exposure of Tiri to these sounds is an animal-facing experiment and needs owner approval.
