"""Search faint or short-lived narrow tones with coherent 4 s and full-window integrations."""

import argparse
import hashlib
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft, signal

from .survey import RATE, REGISTRY, block, digest, fft_block, jobs, render, save_wave


def excess(spectrum, cells):
    # Estimate local noise per independent narrow bin from its surrounding 80 Hz.
    # The exponential median correction avoids treating a neighboring line as background.
    power = np.abs(spectrum) ** 2
    floor = np.median(power.reshape(*power.shape[:-1], -1, cells), axis=-1) / np.log(2)
    floor = np.maximum(floor, np.maximum(1e-18, np.median(floor) * 0.004))
    return (power.reshape(*power.shape[:-1], -1, cells) / floor[..., None]).reshape(power.shape)


def weak_peaks(x, spectrum, n):
    # Full-tile coherent component plus 4 s windows with 50% overlap.
    # A mild taper preserves compact intermittent bursts around a boundary.
    complete = excess(spectrum, 80 * n)
    size = 4 * RATE
    span = len(x)
    tail = ((-span) % (size // 2)) if span >= size else size - span
    data = np.lib.stride_tricks.sliding_window_view(np.pad(x, (0, tail)), size)[:: size // 2]
    window = signal.windows.tukey(size, 0.25).astype("f")
    short = np.zeros(size, dtype="f")
    for frames in np.array_split(data, (len(data) + 3) // 4):
        short = np.maximum(short, excess(fft.fft(frames * window), 320).max(0))
    proposals = []
    for scores, grid, threshold in ((complete, n, 19.0), (short, 4, 16.5)):
        # Circular extension to include zero frequency as a candidate.
        ix = (
            signal.find_peaks(
                np.r_[scores[-1:], scores, scores[:1]], height=threshold, distance=grid * 8
            )[0]
            - 1
        )
        for p in ix:
            if 0 <= p < len(scores):
                hz = (p if p < len(scores) // 2 else p - len(scores)) / grid
                proposals.append((int(round(hz * n)), round(float(scores[p]), 2), grid))
    accepted = []
    for k, score, grid in sorted(proposals, key=lambda z: -z[1]):
        if all(abs(k - a[0]) > 8 * n for a in accepted):
            accepted.append([k, score, grid])
    return accepted


def additional(job):
    folder, work, src, split, left, right, begin, end = job
    name = f"{src['sha256'][:12]}_{left:010}.json"
    first = json.loads((work / "tiles" / name).read_bytes())
    out = work / "deep"
    ledger = out / "tiles" / name
    if ledger.exists():
        result = json.loads(ledger.read_bytes())
        return name, len(result["peaks"]), len(result["channels"])
    if (
        first["bounds"] != [begin, end]
        or first["tile"] != [left, right]
        or first["split"] != split
        or first["sha256"] != src["sha256"]
    ):
        raise ValueError("The original I/Q or tile partition has changed")
    x = block(folder, src, begin, end)
    spectrum, n = fft_block(x)
    if n != first["n"]:
        raise ValueError("Different FFT grid")
    known = np.array([r["k"] for r in first["channels"]])
    proposals = weak_peaks(x, spectrum, n)
    extras = []
    for k, score, grid in proposals:
        if len(known) and abs(known - k).min() <= 9 * n:
            continue
        # Keep even lines without a regular on/off fit. A narrower receiver rejects adjacent QRM.
        pcm, gain = render(spectrum, n, k, len(x) // 6, width=240)
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        path = out / "blind/audio" / (ident + ".wav")
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        save_wave(tmp, pcm)
        tmp.replace(path)
        extras.append(dict(id=ident, k=k, gain=gain, peak=score, pitch=700, width=240))
    doc = dict(first, peaks=proposals, channels=extras)
    tmp = ledger.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf8")
    tmp.replace(ledger)
    return name, len(proposals), len(extras)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=5)
    p.add_argument("--sample", type=int)
    args = p.parse_args()
    rows = json.loads(REGISTRY.read_bytes())
    for f in ["tiles", "blind/audio"]:
        (args.out / "deep" / f).mkdir(parents=True, exist_ok=True)
    work = list(jobs(args.input, args.out, rows))
    if args.sample:
        work = [
            j for j in work if (args.out / "tiles" / f"{j[2]['sha256'][:12]}_{j[4]:010}.json").exists()
        ]
        work = work[:: max(1, len(work) // args.sample)]
    else:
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
    if not args.sample:
        (args.out / "deep/blind/ready").write_text("complete", encoding="utf8")


if __name__ == "__main__":
    main()
