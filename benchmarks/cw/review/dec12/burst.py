"""Frequency-coherent burst search for weak, short, frequency-modulated signals."""

import argparse
import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft, ndimage, signal

from .survey import RATE, REGISTRY, block, digest, fft_block, jobs, render, save_wave


def burst_scores(x):
    """Integrate across ~1 Hz of drift with no requirement that keying be periodic."""
    # A one-second Tukey FFT at half-second steps. Do not discard partial events at the edges.
    padded = np.pad(x, (RATE // 2, (-len(x)) % (RATE // 2) + RATE // 2))
    data = np.lib.stride_tricks.sliding_window_view(padded, RATE)[:: RATE // 2]
    win = signal.windows.tukey(RATE, 0.25).astype("f")
    raw = abs(fft.fft(data * win)) ** 2
    # For an exponential noise floor mean of lower three quartiles is 0.5379 * E[X].
    # A second, slightly wider estimate is less influenced by individual occupied bins.
    cells = raw.reshape(len(raw), -1, 120)
    local = np.partition(cells, 90, axis=2)[:, :, :90].mean(2) / 0.537902
    wide = ndimage.median_filter(local, (3, 3), mode="wrap")
    floor = np.maximum(0.62 * local + 0.38 * wide, np.median(local) * 0.003 + 1e-19)
    power = (cells / floor[..., None]).reshape(raw.shape)
    # Temper a lone large transient since those have already been covered.
    single = np.minimum(power, 19)
    side = np.roll(single, 1, axis=1) + np.roll(single, -1, axis=1)
    joint = single + 0.60 * side
    best = np.zeros(RATE, dtype="f")
    for count, threshold, values in [(8, 35, single), (10, 60, joint), (6, 46, joint), (16, 51, single)]:
        if count > len(raw):
            continue
        csum = np.cumsum(values, axis=0)
        peak = csum[count - 1].copy()
        if len(csum) > count:
            np.maximum(peak, (csum[count:] - csum[:-count]).max(0), out=peak)
        np.maximum(best, peak / threshold, out=best)
    return best


def bursts(x, threshold=0.9):
    power = burst_scores(x)
    idx = signal.find_peaks(np.r_[power[-9:], power, power[:9]], height=threshold, distance=9)[0] - 9
    idx = idx[(0 <= idx) & (idx < RATE)]
    return [
        (int(i) if i < RATE // 2 else int(i - RATE), round(float(power[i]), 5))
        for i in idx[np.argsort(-power[idx])]
    ]


def incremental(events, known, n, threshold=1.0):
    covered = np.zeros(RATE, dtype=bool)
    around = np.arange(-8, 9)
    for k in known:
        covered[(round(k / n) + around) % RATE] = True
    result = []
    for hz, score in events:
        if score >= threshold and not covered[hz]:
            result.append([hz * n, score])
            covered[(hz + around) % RATE] = True
    return result


def additional(job):
    folder, work, src, split, left, right, begin, end, threshold = job
    name = f"{src['sha256'][:12]}_{left:010}.json"
    out = work / "burst"
    ledger = out / "tiles" / name
    if ledger.exists():
        doc = json.loads(ledger.read_bytes())
        if doc["threshold"] != threshold:
            raise ValueError("Cannot mix search thresholds")
        return name, len(doc["peaks"]), len(doc["channels"])
    prior = [
        json.loads((p / "tiles" / name).read_bytes()) for p in [work, work / "deep", work / "transient"]
    ]
    x = block(folder, src, begin, end)
    spectrum, n = fft_block(x)
    for row in prior:
        if (
            row["bounds"] != [begin, end]
            or row["n"] != n
            or row["sha256"] != src["sha256"]
            or row["split"] != split
        ):
            raise ValueError(name)
    candidates = bursts(x, threshold)
    chosen = incremental(candidates, [c["k"] for row in prior for c in row["channels"]], n, threshold)
    extras = []
    for k, score in chosen:
        pcm, gain = render(spectrum, n, k, len(x) // 6, width=168)
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        path = out / "blind/audio" / (ident + ".wav")
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        save_wave(tmp, pcm)
        tmp.replace(path)
        extras.append(dict(id=ident, k=k, gain=gain, peak=score, pitch=700, width=168, grid=1))
    doc = dict(prior[0], peaks=candidates, threshold=threshold, channels=extras)
    tmp = ledger.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf8")
    tmp.replace(ledger)
    return name, len(candidates), len(extras)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--threshold", type=float, required=True)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--available", action="store_true")
    args = p.parse_args()
    for f in ["tiles", "blind/audio"]:
        (args.out / "burst" / f).mkdir(parents=True, exist_ok=True)
    rows = json.loads(REGISTRY.read_bytes())
    work = [j + (args.threshold,) for j in jobs(args.input, args.out, rows)]
    if args.available:
        work = [
            j
            for j in work
            if (args.out / "transient/tiles" / f"{j[2]['sha256'][:12]}_{j[4]:010}.json").exists()
        ]
    for r in rows:
        if digest(args.input / r["file"]) != r["sha256"]:
            raise ValueError(r["file"])
    start = time.time()
    selected = 0
    with ProcessPoolExecutor(args.workers) as pool:
        for i, (name, peaks, extras) in enumerate(pool.map(additional, work)):
            selected += extras
            print(
                i + 1,
                len(work),
                name,
                peaks,
                extras,
                selected,
                round(time.time() - start, 1),
                flush=True,
            )
    if not args.available:
        (args.out / "burst/blind/ready").write_text("complete", encoding="utf8")


if __name__ == "__main__":
    main()
