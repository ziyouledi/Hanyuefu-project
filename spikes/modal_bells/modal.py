"""
Spike S6: can modal synthesis give a believable bronze-bell (编钟) and stone-chime (编磬) timbre?

Modal synthesis: every vibration mode of the struck body is one exponentially decaying sinusoid,
    x(t) = sum_k a_k * sin(2*pi*f_k*t + phi_k) * exp(-6.91 * t / T60_k)
plus a few milliseconds of filtered noise for the mallet contact. No delay lines, no feedback: the
instrument is fully described by a table of (frequency, amplitude, decay) per mode.

Where every number comes from is documented in spikes/modal_bells/REPORT.md. In short:
  MEASURED (replica bells of the Marquis Yi of Zeng set):
    - 正鼓音 / 侧鼓音 fundamentals of six 钮钟 (Wang et al. 2022, Table 3)
    - partial at 2.60 x 正鼓音 (same mode heard at 2.07 x 侧鼓音) on bell a-4 (Wang et al. 2022)
    - one low 甬钟 replica, K3.1: 110.6 Hz / 130.2 Hz (Pan 2009)
    - T60 range 3.7-27.2 s across the replica set, longer for bigger bells (Wu et al. 2013)
  MEASURED on a small scaled model bell, not a Zeng bell (王栢村 et al., 编钟打击声音特性及振动模态探讨):
    - upper partial ratios 3.02, 3.90, 4.14 of the face-strike fundamental
  FEM, not measured (Yoo & Rossing 2006, model BQC163 built from the Zeng upper-row 7th stone):
    - stone-chime mode ratios 1, 2.29, 2.63, 2.72, 5.67, 8.64
  ESTIMATED (no published number found; listening-based, see REPORT.md):
    - every amplitude, the cross-excitation level of the other tone, the T60-vs-pitch mapping,
      the decay of upper modes, the mallet filter, all stone-chime decay times,
      and the stone-chime scale (placeholder pentatonic, not evidence for any Han tuning).

Usage: python3 spikes/modal_bells/modal.py --out outputs/spikes/bells
Depends only on numpy and scipy.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

FS = 48000
LN1000 = np.log(1000.0)  # exp(-LN1000) = -60 dB
MAX_RENDER_S = 10.0  # longest single render; long low bells get a fade-out at the end
MAX_MODE_HZ = 0.45 * FS  # modes above this are dropped (inaudible and would alias)


@dataclass(frozen=True)
class Mode:
    hz: float
    amp_db: float  # level relative to the strongest mode of this strike
    t60: float  # seconds to decay by 60 dB


# --- 编钟 -----------------------------------------------------------------------------------

# Six 钮钟 replicas of the Zeng set, (正鼓音 Hz, 侧鼓音 Hz), measured by Wang et al. 2022, Table 3.
NIUZHONG_REPLICA = {
    "a-1": (521.0, 621.0),
    "a-2": (651.0, 812.0),
    "a-3": (731.0, 919.0),
    "a-4": (1099.0, 1376.0),
    "a-5": (1390.0, 1779.0),
    "a-6": (1987.0, 2329.0),
}
# One low 甬钟 replica (Beijing, 1990 replica set), measured: Pan 2009.
YONGZHONG_K3_1 = (110.6, 130.2)

# Partials above the two fundamentals, as ratios of the 正鼓音 (A) frequency. They belong to the
# bell body, so the same frequencies sound for both strikes; only their levels change.
#   2.60: measured on Zeng replica a-4 (Wang et al. 2022), heard as 2.07 x 侧鼓音 on a side strike.
#   3.02, 3.90, 4.14: measured on a scaled model bell, not a Zeng bell (王栢村 et al.).
UPPER_RATIOS = (2.60, 3.02, 3.90, 4.14)

# ESTIMATED levels (dB). Face strike: A mode dominant, B mode weakly cross-excited.
# Side strike: B mode dominant, A mode weakly cross-excited (Wang et al. 2022 see both peaks in
# both strikes, but give no levels).
FACE_LEVELS = {"A": 0.0, "B": -20.0, "upper": (-8.0, -16.0, -22.0, -26.0)}
SIDE_LEVELS = {"A": -16.0, "B": 0.0, "upper": (-10.0, -18.0, -24.0, -28.0)}

T60_MAX, T60_MIN = 27.2, 3.7  # measured range across the replica set (Wu et al. 2013)
T60_REF_HZ = 110.0  # ESTIMATED: pitch given the longest decay (lowest bells are ~100 Hz)
UPPER_DECAY_EXP = 1.5  # ESTIMATED: T60_k = T60_1 * (f_1 / f_k) ** 1.5 (upper modes die faster)


def bell_t60(f_hz: float) -> float:
    """ESTIMATED mapping onto the measured 3.7-27.2 s range: decay time inversely proportional to pitch."""
    return float(np.clip(T60_MAX * T60_REF_HZ / f_hz, T60_MIN, T60_MAX))


def bell_modes(fa: float, fb: float, strike: str) -> list[Mode]:
    if strike not in ("face", "side"):
        raise ValueError(f"strike must be 'face' or 'side', got {strike!r}")
    if not fa < fb:
        raise ValueError(f"expected 正鼓音 < 侧鼓音, got {fa} / {fb}")
    lv = FACE_LEVELS if strike == "face" else SIDE_LEVELS
    t_a, t_b = bell_t60(fa), bell_t60(fb)
    modes = [Mode(fa, lv["A"], t_a), Mode(fb, lv["B"], t_b)]
    for ratio, db in zip(UPPER_RATIOS, lv["upper"]):
        f = ratio * fa
        modes.append(Mode(f, db, max(0.15, t_a * (fa / f) ** UPPER_DECAY_EXP)))
    return modes


# --- 编磬 -----------------------------------------------------------------------------------

# FEM mode ratios of model BQC163 (163 deg vertex angle, from the Zeng upper-row 7th stone):
# Yoo & Rossing 2006. Not a measurement of an excavated stone.
QING_RATIOS = (1.0, 2.29, 2.63, 2.72, 5.67, 8.64)
QING_LEVELS = (0.0, -9.0, -14.0, -14.0, -24.0, -30.0)  # ESTIMATED
QING_T60_REF = 1.2  # ESTIMATED: fundamental T60 at 600 Hz; no published stone decay data found
QING_T60_REF_HZ = 600.0

# PLACEHOLDER scale: 三分损益 pentatonic on 宫 = D5. Listening only, not evidence for a Han tuning.
QING_GONG_HZ = 587.33
QING_DEGREES = (1.0, 9 / 8, 81 / 64, 3 / 2, 27 / 16, 2.0)


def qing_modes(f1: float) -> list[Mode]:
    t1 = QING_T60_REF * (QING_T60_REF_HZ / f1) ** 0.5
    return [
        Mode(r * f1, db, max(0.08, t1 / r))  # ESTIMATED: T60 inversely proportional to mode ratio
        for r, db in zip(QING_RATIOS, QING_LEVELS)
    ]


# --- rendering -------------------------------------------------------------------------------


def mallet_weight(f_hz: float, cutoff_hz: float) -> float:
    """ESTIMATED soft-mallet spectrum: a short contact acts as a gentle low-pass on the modes."""
    return 1.0 / (1.0 + (f_hz / cutoff_hz) ** 2)


def render(modes: list[Mode], seconds: float, rng: np.random.Generator, *,
           mallet_hz: float, click_db: float, click_band: tuple[float, float]) -> np.ndarray:
    n = int(seconds * FS)
    t = np.arange(n) / FS
    out = np.zeros(n)
    kept = [m for m in modes if m.hz < MAX_MODE_HZ]
    if not kept:
        raise ValueError("every mode is above the usable frequency range")
    for m in kept:
        amp = 10 ** (m.amp_db / 20) * mallet_weight(m.hz, mallet_hz)
        phase = rng.uniform(0, 2 * np.pi)
        out += amp * np.sin(2 * np.pi * m.hz * t + phase) * np.exp(-LN1000 * t / m.t60)
    # Mallet contact: a few ms of band-passed noise (ESTIMATED level and band).
    burst_n = int(0.004 * FS)
    burst = rng.standard_normal(burst_n) * np.hanning(burst_n)
    sos = butter(2, click_band, btype="bandpass", fs=FS, output="sos")
    burst = sosfilt(sos, burst)
    out[:burst_n] += burst / (np.max(np.abs(burst)) + 1e-12) * 10 ** (click_db / 20) * np.max(np.abs(out))
    fade_n = int(0.5 * FS)
    if seconds >= 1.0:
        out[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    return out


def strike_bell(fa: float, fb: float, strike: str, rng: np.random.Generator) -> np.ndarray:
    modes = bell_modes(fa, fb, strike)
    seconds = min(MAX_RENDER_S, max(m.t60 for m in modes) + 0.5)
    return render(modes, seconds, rng, mallet_hz=4000.0, click_db=-28.0, click_band=(800.0, 6000.0))


def strike_qing(f1: float, rng: np.random.Generator) -> np.ndarray:
    modes = qing_modes(f1)
    seconds = min(MAX_RENDER_S, max(m.t60 for m in modes) + 0.5)
    return render(modes, seconds, rng, mallet_hz=6000.0, click_db=-20.0, click_band=(1500.0, 9000.0))


def sequence(notes: list[np.ndarray], step_s: float) -> np.ndarray:
    step = int(step_s * FS)
    total = step * (len(notes) - 1) + max(len(x) for x in notes)
    out = np.zeros(total)
    for i, x in enumerate(notes):
        out[i * step : i * step + len(x)] += x
    return out


def write_wav(path: Path, x: np.ndarray) -> None:
    peak = np.max(np.abs(x))
    if not np.isfinite(peak) or peak == 0:
        raise RuntimeError(f"{path.name}: rendered signal is silent or not finite")
    y = x / peak * 10 ** (-1 / 20)  # normalise to -1 dBFS
    wavfile.write(path, FS, (y * 32767).astype(np.int16))


def top_peaks(x: np.ndarray, n: int = 4) -> list[float]:
    """The n strongest spectral peaks in the first 0.5 s, strongest first (self-check of the render)."""
    seg = x[: int(0.5 * FS)] * np.hanning(int(0.5 * FS))
    spec = np.abs(np.fft.rfft(seg))
    freqs = np.fft.rfftfreq(len(seg), 1 / FS)
    is_peak = (spec[1:-1] > spec[:-2]) & (spec[1:-1] > spec[2:])
    idx = np.where(is_peak)[0] + 1
    idx = idx[np.argsort(spec[idx])[::-1][:n]]
    return [round(float(freqs[i])) for i in idx]  # strongest first


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--out", type=Path, default=Path("outputs/spikes/bells"))
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    fa4, fb4 = NIUZHONG_REPLICA["a-4"]
    singles = {
        "bell_niuzhong_a4_face_zhenggu.wav": strike_bell(fa4, fb4, "face", rng),
        "bell_niuzhong_a4_side_cegu.wav": strike_bell(fa4, fb4, "side", rng),
        "bell_yongzhong_K3-1_face_zhenggu.wav": strike_bell(*YONGZHONG_K3_1, "face", rng),
        "bell_yongzhong_K3-1_side_cegu.wav": strike_bell(*YONGZHONG_K3_1, "side", rng),
        "qing_single_gong.wav": strike_qing(QING_GONG_HZ, rng),
    }
    # 钮钟 tone row: all twelve measured tones of the six replicas in rising order.
    tones = sorted(
        [(fa, "face", fa, fb) for fa, fb in NIUZHONG_REPLICA.values()]
        + [(fb, "side", fa, fb) for fa, fb in NIUZHONG_REPLICA.values()]
    )
    bell_row = sequence([strike_bell(fa, fb, s, rng) for _, s, fa, fb in tones], step_s=0.7)
    qing_row = sequence([strike_qing(QING_GONG_HZ * d, rng) for d in QING_DEGREES], step_s=0.6)

    for name, x in singles.items():
        write_wav(args.out / name, x)
        print(f"{name:40s} {len(x) / FS:5.1f} s  strongest peaks Hz {top_peaks(x)}")
    write_wav(args.out / "bell_niuzhong_row.wav", bell_row)
    write_wav(args.out / "qing_row_placeholder_scale.wav", qing_row)
    print(f"{'bell_niuzhong_row.wav':40s} {len(bell_row) / FS:5.1f} s  (12 measured tones of 6 replica bells)")
    print(f"{'qing_row_placeholder_scale.wav':40s} {len(qing_row) / FS:5.1f} s  (placeholder pentatonic)")


if __name__ == "__main__":
    main()
