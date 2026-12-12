"""Procedural, quiet, cat-tuned prey sounds. Standard library only.

    python -m tiri_parrot.sounds --out local/sounds            # write WAVs + manifest.json
    python -m tiri_parrot.sounds --out local/sounds --check    # also fail on any limit breach
    python -m tiri_parrot.sounds --rate 48000 --seed 3 --out local/sounds48

Five families of short sounds a small prey animal might make: ``chirp`` (rising
bird-like sweep), ``trill`` (rapid chirp series), ``squeak`` (small-rodent tone
with vibrato), ``rustle`` (leaf or paper noise in grains) and ``scurry`` (tiny
feet ticking on a floor). Every clip is generated from a seed, so the same seed
always gives the same bytes.

Limits enforced here (see docs/SOUND-PLAN.md):
- Peak level defaults to -20 dBFS and can never exceed -12 dBFS. Loudness at the
  cat is still a property of the speaker and must be measured per device.
- No clip is longer than 1.5 s. Nothing is continuous.
- Every sound fades in over at least 4 ms, so there is no hard click or sudden
  broadband onset (the startle trigger AUDIO.md forbids).
- Tonal content stays between 1.5 kHz and 7 kHz. That sits inside cats' most
  sensitive band and fits the robot's 16 kHz prompt route. Nothing is
  ultrasonic, at any sample rate.

Nothing here plays audio. Playback is ``sound_cues.py``'s job.
"""
import argparse
from dataclasses import dataclass
import hashlib
import io
import json
import math
import os
import random
import struct
import sys
import wave

SCHEMA_VERSION = 1
DEFAULT_RATE = 16000          # the robot's configured prompt route is 16 kHz mono
SUPPORTED_RATES = (16000, 22050, 44100, 48000)
DEFAULT_PEAK_DBFS = -20.0
HARD_MAX_PEAK_DBFS = -12.0    # no option can make a clip louder than this
MAX_CLIP_S = 1.5
MIN_FADE_S = 0.004
MIN_TONE_HZ = 1500.0
MAX_TONE_HZ = 7000.0          # below Nyquist at 16 kHz; far below ultrasonic
KINDS = ("chirp", "trill", "squeak", "rustle", "scurry")


@dataclass(frozen=True)
class Clip:
    name: str
    kind: str
    rate: int
    samples: tuple  # floats in [-1, 1]

    @property
    def duration_s(self) -> float:
        return len(self.samples) / self.rate

    def peak(self) -> float:
        return max((abs(s) for s in self.samples), default=0.0)

    def peak_dbfs(self) -> float:
        p = self.peak()
        return 20 * math.log10(p) if p > 0 else float("-inf")

    def rms_dbfs(self) -> float:
        if not self.samples:
            return float("-inf")
        r = math.sqrt(sum(s * s for s in self.samples) / len(self.samples))
        return 20 * math.log10(r) if r > 0 else float("-inf")

    def wav_bytes(self) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes(b"".join(struct.pack("<h", int(round(max(-1.0, min(1.0, s)) * 32767)))
                                   for s in self.samples))
        return buf.getvalue()


# --- building blocks -------------------------------------------------------

def _env(n, rate, attack_s, release_s):
    """Raised-cosine attack and release; never shorter than MIN_FADE_S."""
    a = max(int(max(attack_s, MIN_FADE_S) * rate), 1)
    r = max(int(max(release_s, MIN_FADE_S) * rate), 1)
    a, r = min(a, n // 2 or 1), min(r, n // 2 or 1)
    out = [1.0] * n
    for i in range(a):
        out[i] = 0.5 - 0.5 * math.cos(math.pi * i / a)
    for i in range(r):
        out[n - 1 - i] = min(out[n - 1 - i], 0.5 - 0.5 * math.cos(math.pi * i / r))
    return out


def _sweep(rate, dur, f0, f1, curve=1.0, vib_hz=0.0, vib_depth=0.0, harmonic=0.0):
    """Sine whose pitch glides f0 -> f1; optional vibrato and a quiet 2nd harmonic."""
    n = max(int(dur * rate), 2)
    out, phase, phase2 = [], 0.0, 0.0
    for i in range(n):
        x = i / (n - 1)
        f = f0 + (f1 - f0) * (x ** curve)
        if vib_depth:
            f += vib_depth * math.sin(2 * math.pi * vib_hz * i / rate)
        f = min(max(f, MIN_TONE_HZ), MAX_TONE_HZ)
        phase += 2 * math.pi * f / rate
        s = math.sin(phase)
        if harmonic and 2 * f <= MAX_TONE_HZ:
            phase2 += 4 * math.pi * f / rate
            s += harmonic * math.sin(phase2)
        else:
            phase2 += 4 * math.pi * f / rate
        out.append(s)
    return out


def _bandpass(xs, rate, center, q):
    """RBJ biquad band-pass (constant 0 dB peak gain)."""
    w0 = 2 * math.pi * center / rate
    alpha = math.sin(w0) / (2 * q)
    b0, b2 = alpha, -alpha
    a0, a1, a2 = 1 + alpha, -2 * math.cos(w0), 1 - alpha
    b0, b2, a1, a2 = b0 / a0, b2 / a0, a1 / a0, a2 / a0
    y1 = y2 = x1 = x2 = 0.0
    out = []
    for x in xs:
        y = b0 * x + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


def _mix(dst, src, at):
    for i, s in enumerate(src):
        j = at + i
        if j >= len(dst):
            break
        dst[j] += s


def _shape(xs, env):
    return [x * e for x, e in zip(xs, env)]


# --- recipes ---------------------------------------------------------------

def _chirp(rng, rate):
    buf = [0.0] * int(0.6 * rate)
    at = int(0.01 * rate)
    for _ in range(rng.randint(1, 3)):
        dur = rng.uniform(0.04, 0.09)
        f0 = rng.uniform(2500, 4000)
        f1 = rng.uniform(4500, 6500)
        if rng.random() < 0.3:
            f0, f1 = f1, f0  # an occasional falling chirp
        tone = _sweep(rate, dur, f0, f1, curve=rng.uniform(0.6, 1.6), harmonic=0.15)
        _mix(buf, _shape(tone, _env(len(tone), rate, 0.008, 0.02)), at)
        at += len(tone) + int(rng.uniform(0.04, 0.08) * rate)
    return buf[:at]


def _trill(rng, rate):
    count, gap = rng.randint(5, 9), rng.uniform(0.045, 0.06)
    base = rng.uniform(3500, 5000)
    buf = [0.0] * int((count * gap + 0.1) * rate)
    for k in range(count):
        tone = _sweep(rate, 0.025, base, base + rng.uniform(400, 900), harmonic=0.1)
        tone = _shape(tone, _env(len(tone), rate, 0.006, 0.01))
        _mix(buf, [s * (0.6 + 0.4 * math.sin(math.pi * (k + 1) / (count + 1))) for s in tone],
             int((0.01 + k * gap) * rate))
    return buf


def _squeak(rng, rate):
    buf = [0.0] * int(0.5 * rate)
    at = int(0.01 * rate)
    for _ in range(rng.randint(1, 2)):
        dur = rng.uniform(0.06, 0.14)
        f = rng.uniform(4000, 6000)
        tone = _sweep(rate, dur, f, f - rng.uniform(200, 600), curve=2.0,
                      vib_hz=rng.uniform(25, 40), vib_depth=rng.uniform(150, 300), harmonic=0.0)
        _mix(buf, _shape(tone, _env(len(tone), rate, 0.012, 0.03)), at)
        at += len(tone) + int(rng.uniform(0.05, 0.1) * rate)
    return buf[:at]


def _rustle(rng, rate):
    dur = rng.uniform(0.3, 0.9)
    n = int(dur * rate)
    noise = [rng.uniform(-1, 1) for _ in range(n)]
    noise = _bandpass(noise, rate, rng.uniform(2200, 4500), rng.uniform(0.8, 1.4))
    grains = [0.0] * n
    t = 0
    while t < n:
        g = int(rng.uniform(0.01, 0.04) * rate)
        amp = rng.uniform(0.3, 1.0)
        for i, e in enumerate(_env(g, rate, 0.004, 0.012)):
            if t + i < n:
                grains[t + i] = max(grains[t + i], amp * e)
        t += int(rng.uniform(0.008, 0.05) * rate)
    return _shape([a * b for a, b in zip(noise, grains)], _env(n, rate, 0.03, 0.08))


def _scurry(rng, rate):
    steps = rng.randint(4, 9)
    buf = [0.0] * int((steps * 0.1 + 0.05) * rate)
    at = int(0.01 * rate)
    center = rng.uniform(3000, 5500)
    for _ in range(steps):
        g = int(rng.uniform(0.005, 0.012) * rate)
        tick = _bandpass([rng.uniform(-1, 1) for _ in range(g)], rate, center, 2.0)
        _mix(buf, _shape(tick, _env(g, rate, 0.002, 0.004)), at)
        at += int(rng.uniform(0.03, 0.09) * rate)
    return buf[:at + int(0.02 * rate)]


_RECIPES = {"chirp": _chirp, "trill": _trill, "squeak": _squeak,
            "rustle": _rustle, "scurry": _scurry}


def _dc_free(xs):
    m = sum(xs) / len(xs) if xs else 0.0
    return [x - m for x in xs]


def make_clip(kind, seed, *, rate=DEFAULT_RATE, peak_dbfs=DEFAULT_PEAK_DBFS, variant=1) -> Clip:
    if kind not in _RECIPES:
        raise ValueError(f"unknown kind {kind!r}")
    if rate not in SUPPORTED_RATES:
        raise ValueError(f"rate must be one of {SUPPORTED_RATES}")
    if not (isinstance(peak_dbfs, (int, float)) and math.isfinite(peak_dbfs)):
        raise ValueError("peak_dbfs must be finite")
    peak_dbfs = min(float(peak_dbfs), HARD_MAX_PEAK_DBFS)
    rng = random.Random(f"{kind}:{seed}:{variant}")
    xs = _RECIPES[kind](rng, rate)[: int(MAX_CLIP_S * rate)]
    xs = _dc_free(xs)
    xs = _shape(xs, _env(len(xs), rate, MIN_FADE_S, MIN_FADE_S))  # keep edges silent
    p = max((abs(x) for x in xs), default=0.0)
    gain = (10 ** (peak_dbfs / 20)) / p if p > 0 else 0.0
    return Clip(f"{kind}-{variant}", kind, rate, tuple(x * gain for x in xs))


def make_library(seed=1, *, rate=DEFAULT_RATE, variants=3, peak_dbfs=DEFAULT_PEAK_DBFS):
    """``variants`` clips per kind, named ``<kind>-<n>``. Deterministic for a seed."""
    if type(variants) is not int or not 1 <= variants <= 10:
        raise ValueError("variants must be an int in 1..10")
    return {c.name: c for c in (make_clip(k, seed, rate=rate, peak_dbfs=peak_dbfs, variant=v)
                                for k in KINDS for v in range(1, variants + 1))}


def check_clip(clip: Clip) -> list:
    """Human-readable limit violations; empty means the clip is within limits."""
    problems = []
    if clip.peak_dbfs() > HARD_MAX_PEAK_DBFS + 0.01:
        problems.append(f"{clip.name}: peak {clip.peak_dbfs():.1f} dBFS above {HARD_MAX_PEAK_DBFS}")
    if clip.duration_s > MAX_CLIP_S:
        problems.append(f"{clip.name}: {clip.duration_s:.2f} s longer than {MAX_CLIP_S}")
    if clip.duration_s < 0.02:
        problems.append(f"{clip.name}: too short")
    head = clip.samples[: max(int(0.001 * clip.rate), 1)]
    if head and max(abs(s) for s in head) > 0.05 * max(clip.peak(), 1e-9):
        problems.append(f"{clip.name}: onset is not faded in")
    if abs(clip.samples[-1]) > 0.01 * max(clip.peak(), 1e-9):
        problems.append(f"{clip.name}: tail is not faded out")
    if any(not math.isfinite(s) for s in clip.samples):
        problems.append(f"{clip.name}: non-finite sample")
    return problems


def manifest_entry(clip: Clip, wav: bytes) -> dict:
    return {"name": clip.name, "kind": clip.kind, "file": f"{clip.name}.wav", "rate": clip.rate,
            "duration_s": round(clip.duration_s, 3), "peak_dbfs": round(clip.peak_dbfs(), 2),
            "rms_dbfs": round(clip.rms_dbfs(), 2), "sha256": hashlib.sha256(wav).hexdigest()}


def write_library(lib: dict, out_dir: str, seed: int) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    entries = []
    for clip in lib.values():
        wav = clip.wav_bytes()
        with open(os.path.join(out_dir, f"{clip.name}.wav"), "wb") as f:
            f.write(wav)
        entries.append(manifest_entry(clip, wav))
    manifest = {"schema": SCHEMA_VERSION, "generator": "tiri_parrot.sounds", "seed": seed,
                "peak_ceiling_dbfs": HARD_MAX_PEAK_DBFS, "tone_band_hz": [MIN_TONE_HZ, MAX_TONE_HZ],
                "clips": entries}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="directory for WAVs and manifest.json")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--rate", type=int, default=DEFAULT_RATE, choices=SUPPORTED_RATES)
    parser.add_argument("--variants", type=int, default=3)
    parser.add_argument("--peak-dbfs", type=float, default=DEFAULT_PEAK_DBFS,
                        help=f"target peak, capped at {HARD_MAX_PEAK_DBFS} dBFS")
    parser.add_argument("--check", action="store_true", help="exit 1 if any clip breaks a limit")
    args = parser.parse_args(argv)
    lib = make_library(args.seed, rate=args.rate, variants=args.variants, peak_dbfs=args.peak_dbfs)
    manifest = write_library(lib, args.out, args.seed)
    for e in manifest["clips"]:
        print(f"{e['file']:<14} {e['duration_s']:5.2f}s peak {e['peak_dbfs']:6.1f} dBFS "
              f"rms {e['rms_dbfs']:6.1f} dBFS {e['sha256'][:12]}")
    problems = [p for c in lib.values() for p in check_clip(c)]
    for p in problems:
        print(f"VIOLATION {p}")
    print(f"{len(lib)} clips, {len(problems)} violations, seed {args.seed}, {args.rate} Hz -> {args.out}")
    return 1 if args.check and problems else 0


if __name__ == "__main__":
    sys.exit(main())
