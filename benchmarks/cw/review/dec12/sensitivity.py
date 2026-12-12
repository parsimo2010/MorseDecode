"""Check RF detection by injecting known, independent Morse carriers into copies of training I/Q."""

import argparse
import itertools
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import signal

from .burst import bursts, incremental
from .controls import keying
from .deep import weak_peaks
from .survey import (
    AUDIO,
    GRID,
    RATE,
    REGISTRY,
    baseband,
    block,
    fft_block,
    locate,
    morphology,
    peaks,
    plausible,
)
from .transients import proposals


def experiment(job):
    index, folder, src, conditions, mode = job
    rng = np.random.default_rng([21713, index])
    samples = 36 * RATE
    end = src["partition"][0][1]
    left = int(rng.integers(0, end - samples))
    x = block(folder, src, left, left + samples)
    fs, psd = signal.welch(x, RATE, nperseg=12000, return_onesided=False)
    offsets = np.linspace(-21000, 21000, len(conditions)) + rng.uniform(-1000, 1000, len(conditions))
    t = np.arange(samples) / RATE
    for hz, (wpm, snr, seconds, jitter) in zip(offsets, conditions):
        seconds = int(seconds)
        noise = 250 * np.median(psd[abs(fs - hz) < 240])
        code, _ = keying(rng, 36 * AUDIO, wpm, jitter)
        # A short exposure can begin or end partway through a code group.
        pos = int(rng.integers(4, 32 - seconds)) if seconds < 28 else 4
        code[: pos * AUDIO] = 0
        code[(pos + seconds) * AUDIO :] = 0
        env = signal.resample_poly(code, 6, 1)
        if mode != "unmodified":
            phase = (
                hz * t
                if mode == "stationary"
                else hz * t + 0.035 * t**2 + 0.27 * np.sin(2 * np.pi * t * 0.24)
            )
            x += np.sqrt(noise * 10 ** (snr / 10)) * env * np.exp(2j * np.pi * phase)
    spectrum, n = fft_block(x)
    found, seen, tracks = [], [], []
    for pos, score, peak in peaks(x):
        k = locate(spectrum, n, pos)
        tracks.append([pos, score, peak, k, None])
        if any(abs(k - p) < 10 * n for p in seen):
            continue
        seen.append(k)
        tests = morphology(baseband(spectrum, n, k, GRID)[: len(x) * GRID // RATE])
        if plausible(tests):
            found.append(k / n)
    combined = found + [
        k / n for k, score, grid in weak_peaks(x, spectrum, n) if all(abs(k / n - f) > 9 for f in found)
    ]
    _, extra = proposals(
        x, n, dict(channels=[dict(k=round(f * n)) for f in combined], peaks=tracks), dict(channels=[])
    )
    all_passes = combined + [k / n for k, _, _ in extra]
    short = incremental(bursts(x, 0.65), [round(k * n) for k in all_passes], n, 0.65)
    return [
        dict(
            wpm=int(w),
            snr=int(snr),
            seconds=int(sec),
            jitter=float(jitter),
            mode=mode,
            source=src["sha256"],
            start=left,
            hz=round(hz, 3),
            located=bool(any(abs(k / n - hz) <= 10 for k in seen)),
            primary=bool(any(abs(f - hz) <= 10 for f in found)),
            all_passes=bool(any(abs(f - hz) <= 10 for f in all_passes)),
            burst=max((p for k, p in short if abs(k / n - hz) <= 10), default=0),
            extra_counts=[sum(p >= q / 100 for k, p in short) for q in range(65, 121, 5)],
            detected=bool(any(abs(f - hz) <= 10 for f in combined)),
        )
        for hz, (w, snr, sec, jitter) in zip(offsets, conditions)
    ]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    sources = [
        r
        for r in json.loads(REGISTRY.read_bytes())
        if r["partition"][0][2] == "train" and r["partition"][0][1] >= RATE * 180
    ]
    conditions = (
        list(
            itertools.product(
                [5, 10, 18, 30, 48, 65], [-11, -8, -5, -2, 1, 5, 12], [5, 28], [0.015, 0.18]
            )
        )
        * 4
    )
    np.random.default_rng(52388).shuffle(conditions)
    jobs = [
        (i, args.input, sources[i % len(sources)], group, mode)
        for mode in ["stationary", "drift", "unmodified"]
        for i, group in enumerate(np.array_split(conditions, 56))
    ]
    with ProcessPoolExecutor(args.workers) as workers:
        rows = [r for group in workers.map(experiment, jobs) for r in group]
    args.out.write_bytes(("".join(json.dumps(r) + "\n" for r in rows)).encode())
    for key in ("mode", "snr", "seconds", "wpm", "jitter"):
        totals = Counter(r[key] for r in rows)
        hits = Counter(r[key] for r in rows if r["all_passes"])
        print(key, [(x, hits[x], totals[x]) for x in sorted(totals)])


if __name__ == "__main__":
    main()
