"""Identify alternating and stepped tones masquerading as single-carrier Morse."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.fft import rfft

from ... import benchmark
from .coverage import read_line
from .publish import write
from .resolve import load_json
from .survey import digest


def inspect(pcm, pitch, dit):
    """Measure off-centre tones through every apparent silence, with no text input.

    Separate the short and long keying regimes. Estimate power every half
    analysis width. Each score compares changing time frames of one clip.
    Long periods at other fixed frequencies are evident at very slow speeds.
    """
    sr = 8000
    width = round(sr * np.clip(0.46 * dit, 0.036, 0.147))
    if len(pcm) < width * 3:
        return None
    frames = np.lib.stride_tricks.sliding_window_view(pcm, width)[:: max(1, width // 3)]
    n = 4096 if dit >= 0.17 else 1024
    df = sr / n
    center = round(pitch / df)
    radius = round(220 / df)
    raw = frames.astype("f") * np.hanning(width).astype("f")
    power = abs(rfft(raw, n, axis=1)[:, center - radius : center + radius + 1]) ** 2
    bins = np.arange(-radius, radius + 1)
    main = np.abs(bins) <= max(1, round(0.55 * sr / width / df))
    away = np.abs(bins) >= round(1.55 * sr / width / df)
    target = power[:, main].max(axis=1)
    remote = power[:, away].max(axis=1)
    level = np.quantile(target, 0.84)
    if level <= 0:
        return None
    down = target >= level * 0.42
    up = target <= level * 0.12
    if not down.any() or not up.any():
        return None
    # Record simultaneous energy as well. A strong adjacent sender might
    # overlap the entire message or sometimes drop out during the gaps.
    other = remote >= level * 0.13
    active = np.count_nonzero(up & other)
    locations = bins[away][np.argmax(power[up & other][:, away], axis=1)]
    peaks = Counter(round(float(i * df), 1) for i in locations)
    occupied = down | other
    return dict(
        frames=len(frames),
        down=int(down.sum()),
        up=int(up.sum()),
        occupied=round(float(occupied.mean()), 4),
        overlapping=round(float(other[down].mean()), 4),
        filled_gaps=round(float(active / up.sum()), 4),
        strongest_offsets=peaks.most_common(6),
        resolution_hz=round(sr / width, 2),
    )


def audit(source):
    files = {k: source / (k + ".jsonl.gz") for k in ("catalog", "evidence")}
    lock = load_json(source / "lock.json")
    if any(digest(p) != lock[k] for k, p in files.items()):
        raise ValueError("Changed text or clock")
    evidence = read_line(files["evidence"])
    result = []
    counts = Counter()
    for recording in read_line(files["catalog"]):
        for c in recording["clips"]:
            g = next(evidence)
            if (c["id"], c["pcm_sha256"]) != (g["id"], g["pcm_sha256"]):
                raise ValueError("Inconsistent timed guide")
            samples = np.frombuffer(benchmark.clip_audio(source, recording, c), dtype="<i2")
            dit = (c["measurements"].get("dit_ms") or 50.0) / 1000
            m = inspect(samples, g["guide"]["pitch"], dit)
            counts["checked"] += 1
            if m is not None:
                counts["measurable"] += 1
                flag = (
                    m["filled_gaps"] >= 0.90
                    and m["overlapping"] <= 0.14
                    and m["up"] >= 6
                    and m["down"] >= 6
                )
                if flag or dit >= 0.175:
                    result.append(dict(id=c["id"], dit=dit, trigger=flag, **m))
                counts["flagged"] += int(flag)
    if next(evidence, None) is not None or counts["checked"] != sum(
        v["clips"] for v in lock["split"].values()
    ):
        raise ValueError("Incomplete check")
    return dict(
        lock=digest(source / "lock.json"), script=digest(Path(__file__)), counts=counts, examples=result
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    data = audit(args.folder)
    write(args.out, data)
    print(data["counts"], flush=True)
