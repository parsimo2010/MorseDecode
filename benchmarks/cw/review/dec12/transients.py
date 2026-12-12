"""Clock-free search for short, drifting or uneven signals in the rest of the surveyed band."""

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


def time_frequency(x, resolution):
    """Independent short-time spectra at two grid phases. Normalize locally in time and frequency."""
    size = RATE // resolution
    span = len(x)
    count = (span + size - 1) // size
    x = np.pad(x, (0, (count + 1) * size - span))
    window = signal.windows.hann(size, sym=False).astype("f")
    # Use local spatial and temporal medians so strong impulsive static raises its own noise estimate.
    series = []
    for shift in [0, size // 2]:
        spectrum = fft.fft(x[shift : shift + count * size].reshape(count, size) * window)
        power = abs(spectrum) ** 2
        width = 240 // resolution
        group = power.reshape(count, -1, width)
        floor = np.median(group, axis=2) / np.log(2.0)
        frequency = ndimage.median_filter(floor, (1, 3), mode="wrap")
        temporal = ndimage.median_filter(floor, (min(9, count), 1), mode="nearest")
        level = np.maximum(np.sqrt(frequency * temporal), np.median(floor) * 0.003 + 1e-20)
        # A time-local increase over the whole passband is consistent with an impulse.
        inflation = np.median(floor, axis=1) / max(np.median(floor), 1e-20)
        level *= np.maximum(1, np.sqrt(inflation))[:, None]
        values = (group / level[..., None]).reshape(power.shape).astype("f")
        series.append(values)
    return np.maximum(*series)


def intermittent(x):
    """No dot length, speed, duty cycle, element shape, or minimum character count is required."""
    events = []
    for hz in (2, 16):
        p = time_frequency(x, hz)
        # One burst, a short run of multiple changes, and a slower persistent track.
        candidates = [(p.max(0), 21 if hz == 16 else 16)]
        for seconds in (2, 8):
            count = seconds * hz
            if len(p) < count:
                continue
            # Several possible carrier slopes through the time-frequency plane.
            best = np.zeros(p.shape[1], dtype="f")
            width = count if hz == 2 else count // 2
            for slope in [-1, 0, 1] if hz == 2 else [0]:
                for start in range(0, len(p) - width + 1, max(1, width // 2)):
                    part = p[start : start + width]
                    if slope:
                        part = np.stack(
                            [
                                np.roll(y, round(slope * (i - width / 2) / (hz * hz)))
                                for i, y in enumerate(part)
                            ]
                        )
                    best = np.maximum(best, part.mean(0))
            # The null mean after taking two offset time frames is approximately 1.5.
            candidates.append((best, 1.77 + 7.4 / np.sqrt(width) + 9 / width))
        relative = np.maximum.reduce([values / th for values, th in candidates])
        where = (
            signal.find_peaks(
                np.r_[relative[-1:], relative, relative[:1]], height=1.0, distance=max(1, 10 // hz)
            )[0]
            - 1
        )
        for i in where:
            if 0 <= i < len(relative):
                freq = int((i if i < len(relative) // 2 else i - len(relative)) * hz)
                events.append((freq, round(float(relative[i]), 4), hz))
    return sorted(events, key=lambda r: -r[1])


def proposals(x, n, primary, deep):
    # Retain all earlier first-pass spectral peaks that did not pass a keying test.
    # A frequency is already covered only if it is close to an actual review center.
    known = [c["k"] for doc in [primary, deep] for c in doc["channels"]]
    old = [(k, score, 0) for _, score, _, k, _ in primary["peaks"]]
    events = intermittent(x)
    fresh = [(freq * n, score, hz) for freq, score, hz in events]
    chosen = []
    grid = np.zeros(RATE, dtype=bool)

    def cover(k):
        center = round(k / n)
        grid[(np.arange(-8, 9) + center) % RATE] = True

    for k in known:
        cover(k)
    for k, score, hz in old + fresh:
        if not grid[round(k / n) % RATE]:
            chosen.append([int(k), score, hz])
            cover(k)
    return events, chosen


def additional(job):
    folder, work, src, split, left, right, begin, end = job
    name = f"{src['sha256'][:12]}_{left:010}.json"
    out = work / "transient"
    ledger = out / "tiles" / name
    if ledger.exists():
        doc = json.loads(ledger.read_bytes())
        return name, len(doc["peaks"]), len(doc["channels"])
    primary, deep = [json.loads((d / "tiles" / name).read_bytes()) for d in [work, work / "deep"]]
    x = block(folder, src, begin, end)
    spectrum, n = fft_block(x)
    for row in [primary, deep]:
        if (
            row["bounds"] != [begin, end]
            or row["tile"] != [left, right]
            or row["n"] != n
            or row["sha256"] != src["sha256"]
            or row["split"] != split
        ):
            raise ValueError(name)
    events, chosen = proposals(x, n, primary, deep)
    extras = []
    for k, score, hz in chosen:
        pcm, gain = render(spectrum, n, k, len(x) // 6, width=184)
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        path = out / "blind/audio" / (ident + ".wav")
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        save_wave(tmp, pcm)
        tmp.replace(path)
        extras.append(dict(id=ident, k=k, gain=gain, peak=score, pitch=700, width=184, grid=hz))
    doc = dict(primary, peaks=events, channels=extras)
    tmp = ledger.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf8")
    tmp.replace(ledger)
    return name, len(events), len(extras)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--sample", type=int)
    p.add_argument("--available", action="store_true")
    args = p.parse_args()
    for f in ["tiles", "blind/audio"]:
        (args.out / "transient" / f).mkdir(parents=True, exist_ok=True)
    rows = json.loads(REGISTRY.read_bytes())
    work = list(jobs(args.input, args.out, rows))
    if args.sample or args.available:
        work = [
            j
            for j in work
            if (args.out / "deep/tiles" / f"{j[2]['sha256'][:12]}_{j[4]:010}.json").exists()
        ]
        if args.sample:
            work = work[:: max(1, len(work) // args.sample)]
    if not args.sample:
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
    if not (args.sample or args.available):
        (args.out / "transient/blind/ready").write_text("complete", encoding="utf8")


if __name__ == "__main__":
    main()
