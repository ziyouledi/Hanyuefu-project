"""
Spike: can a cheap physical model give a usable Han-dynasty 瑟 (se) timbre? Silk strings only
(Han instruments had no steel strings).

String model: extended Karplus-Strong (Jaffe & Smith 1983)
  - loop: delay z^-N, two-point loss filter (brightness S), allpass for fractional tuning,
    loop gain from a target decay time T60;
  - excitation: low-passed noise burst (finger pluck) with a pluck-position notch.
v2 additions (each can be switched off to A/B it):
  - 三分损益 tuning instead of 12-TET (pitch ratios built from 3:2 and 4:3);
  - sympathetic resonance: all strings of the instrument pick up the bridge signal and ring
    along at their own pitches;
  - tension-modulation pitch glide: a hard pluck starts slightly sharp and settles.
Body: a few peaking resonances approximating a long hollow wooden box.

All parameter values are listening-based guesses, NOT measured from an excavated or replica instrument.
PLACEHOLDERS (not evidence-based): the pentatonic string tuning, 宫 = D, and the string count/range.
Han theory had 12 lü and 7 degrees; which pitches a given piece's se tuning used is an open evidence question.
The test phrase is invented for timbre listening only, not a reconstruction.

Usage: python3 spikes/se_physical_model/se_pluck.py [--out outputs/spikes/se]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import lfilter

FS = 48000
REF_HZ = 147.0


@dataclass(frozen=True)
class Preset:
    name: str
    tuning: str = "sanfen"  # "sanfen" (三分损益) or "et12" (12-tone equal temperament)
    sympathetic: float = 0.0  # bridge -> other strings coupling (normalized to each string's resonance); 0 disables
    glide_cents: float = 0.0  # initial sharpness of a full-velocity pluck; 0 disables
    brightness_s: float = 0.42  # loop loss filter: 0 = brightest, 0.5 = darkest (silk: dark)
    t60_ref: float = 2.2  # decay time (s) at REF_HZ
    pluck_pos: float = 0.22  # pluck position as a fraction of string length
    excite_lp: float = 0.55  # one-pole coefficient for the noise burst, higher = softer attack
    body_gain_db: float = 6.0


PRESETS = [
    Preset("v1_et12", tuning="et12"),  # the first spike: 12-TET, no sympathy, no glide
    Preset("v2_no_sympathetic", glide_cents=18.0),
    Preset("v2_full", sympathetic=0.05, glide_cents=18.0),
]

# Pentatonic degrees: 12-TET semitones vs 三分损益 ratios (宫 1, 徵 3/2, 商 9/8, 羽 27/16, 角 81/64).
SEMITONES = {"宫": 0, "商": 2, "角": 4, "徵": 7, "羽": 9}
SANFEN = {"宫": Fraction(1), "商": Fraction(9, 8), "角": Fraction(81, 64), "徵": Fraction(3, 2), "羽": Fraction(27, 16)}
GONG_HZ = 146.83  # 宫 at D3, listening placeholder only


def degree_hz(name: str, octave: int, tuning: str) -> float:
    if tuning == "et12":
        return GONG_HZ * 2 ** ((SEMITONES[name] + 12 * octave) / 12)
    if tuning == "sanfen":
        return GONG_HZ * float(SANFEN[name]) * 2**octave
    raise ValueError(f"unknown tuning '{tuning}'")


def string_tuning(tuning: str) -> list[float]:
    """Placeholder 25-string se tuning: pentatonic from 宫 one octave below GONG_HZ upward."""
    names = list(SEMITONES)
    return [degree_hz(names[i % 5], i // 5 - 1, tuning) for i in range(25)]


def string_filter(f0: float, p: Preset) -> tuple[np.ndarray, np.ndarray, float]:
    if not 30 <= f0 <= FS / 8:
        raise ValueError(f"f0={f0:.1f} Hz outside supported range")
    s = p.brightness_s
    period = FS / f0
    n = int(np.floor(period - s - 0.1))
    frac = period - s - n  # remaining delay for the allpass, in [0.1, 1.1)
    c = (1 - frac) / (1 + frac)
    t60 = p.t60_ref * (REF_HZ / f0) ** 0.5  # higher strings die faster
    g = 0.001 ** (1 / (f0 * t60))
    # H(z) = A_den / (A_den - g z^-N L(z) A_num), L = (1-s) + s z^-1, A = (c + z^-1)/(1 + c z^-1)
    num = np.array([1.0, c])
    den = np.zeros(n + 3)
    den[0], den[1] = 1.0, c
    den[n : n + 3] -= g * np.convolve([1 - s, s], [c, 1.0])
    return num, den, g


def glide(y: np.ndarray, cents: float, tau: float = 0.08) -> np.ndarray:
    """Time-warp a note so it starts `cents` sharp and settles with time constant tau."""
    if cents == 0:
        return y
    t = np.arange(len(y)) / FS
    ratio = 2 ** (cents * np.exp(-t / tau) / 1200)
    phase = np.cumsum(ratio)  # read position in samples
    return np.interp(phase, np.arange(len(y)), y, right=0.0)


def pluck(f0: float, dur: float, p: Preset, velocity: float, seed: int) -> np.ndarray:
    num, den, _ = string_filter(f0, p)
    n = len(den) - 3
    rng = np.random.default_rng(seed)
    burst = lfilter([1 - p.excite_lp], [1, -p.excite_lp], rng.uniform(-1, 1, n))
    k = max(1, round(p.pluck_pos * n))
    burst = burst - np.concatenate([np.zeros(k), burst[:-k]])  # pluck-position notch
    x = np.zeros(int(dur * FS))
    x[: len(burst)] = burst * velocity
    return glide(lfilter(num, den, x), p.glide_cents * velocity)


def peaking(f0: float, gain_db: float, q: float) -> tuple[np.ndarray, np.ndarray]:
    a = 10 ** (gain_db / 40)
    w = 2 * np.pi * f0 / FS
    alpha = np.sin(w) / (2 * q)
    b = np.array([1 + alpha * a, -2 * np.cos(w), 1 - alpha * a])
    d = np.array([1 + alpha / a, -2 * np.cos(w), 1 - alpha / a])
    return b / d[0], d / d[0]


def body(y: np.ndarray, p: Preset) -> np.ndarray:
    for f, q in [(95, 3.0), (190, 4.0), (310, 4.0), (520, 3.0)]:  # guessed box modes
        b, a = peaking(f, p.body_gain_db, q)
        y = lfilter(b, a, y)
    b, a = peaking(3500, -4.0, 0.7)  # gentle HF roll-off of wood
    return lfilter(b, a, y)


def render(events: list[tuple[float, int, float]], total: float, p: Preset) -> np.ndarray:
    """events: (start_s, string_index, velocity). Plucks a string of the placeholder tuning."""
    tuning = string_tuning(p.tuning)
    n_samples = int(total * FS)
    per_string: dict[int, np.ndarray] = {}
    for i, (start, sidx, vel) in enumerate(events):
        i0 = int(start * FS)
        note = pluck(tuning[sidx], total - start, p, vel, seed=i)
        sig = per_string.setdefault(sidx, np.zeros(n_samples))
        sig[i0 : i0 + len(note)] += note[: n_samples - i0]
    bridge = sum(per_string.values())
    out = bridge.copy()
    if p.sympathetic > 0:
        # One-way coupling: each string is driven by the bridge signal of the OTHER plucked strings and
        # rings at its own pitch. Input is scaled by (1 - g), the inverse of the string's resonant gain,
        # so `sympathetic` is roughly the steady-state amplitude ratio at a shared harmonic.
        # Feedback from sympathetic strings back into the bridge is ignored.
        for k, f0 in enumerate(tuning):
            num, den, g = string_filter(f0, p)
            drive = bridge - per_string.get(k, 0.0)
            out += lfilter(num, den, p.sympathetic * (1 - g) * drive)
    out = body(out, p)
    peak = np.max(np.abs(out))
    if not np.isfinite(peak) or peak == 0:
        raise RuntimeError("render produced silent or unstable output")
    return out / peak * 0.89  # about -1 dBFS


def idx(name: str, octave: int) -> int:
    """String index of a degree; octave 0 = the octave starting at GONG_HZ."""
    return list(SEMITONES).index(name) + 5 * (octave + 1)


def scale_events() -> list[tuple[float, int, float]]:
    seq = [(d, 0) for d in SEMITONES] + [(d, 1) for d in SEMITONES] + [("宫", 2)]
    return [(i * 0.6, idx(d, o), 0.9) for i, (d, o) in enumerate(seq)]


def phrase_events() -> list[tuple[float, int, float]]:
    beat = 0.5
    line = [
        (1, "宫", 1, 1.0), (1, "商", 1, 0.8), (2, "角", 1, 0.9), (1, "徵", 1, 1.0), (1, "角", 1, 0.7),
        (2, "商", 1, 0.8), (1, "羽", 0, 0.9), (1, "宫", 1, 0.8), (1, "商", 1, 0.7), (1, "角", 1, 0.8),
        (4, "宫", 1, 1.0),
    ]
    events, t = [], 0.0
    for beats, d, o, v in line:
        events.append((t, idx(d, o), v))
        if beats >= 2:  # octave-below on long notes
            events.append((t, idx(d, o - 1), v * 0.6))
        t += beats * beat
    return events


def single_events() -> list[tuple[float, int, float]]:
    return [(0.0, idx("宫", 0), 1.0)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs/spikes/se")
    out_dir = Path(ap.parse_args().out)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = [("scale", scale_events(), 10.0), ("phrase", phrase_events(), 10.0), ("single", single_events(), 5.0)]
    for p in PRESETS:
        for label, events, total in jobs:
            path = out_dir / f"{p.name}_{label}.wav"
            wavfile.write(path, FS, (render(events, total, p) * 32767).astype(np.int16))
            print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
