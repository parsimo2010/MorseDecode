"""Check short mark/gap cores for another carrier that fills every gap."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.fft import rfft
from scipy.signal.windows import tukey

from ... import benchmark
from .coverage import read_line
from .publish import write
from .resolve import load_json
from .survey import digest

# A 31 ms analysis window can straddle three symbols of 100 baud data.
# Use short tapered observations at the centers of whole keyed intervals.
# Give each transition one vote regardless of how long a signal was held.
WINDOWS = {n: tukey(n, 0.35).astype("f") for n in (68, 104, 160)}
FREQ = np.arange(15, 80) * (8000.0 / 512)


def inspect(pcm, pitch, edges):
    marks = [(round(a * 8000), round(b * 8000)) for k in edges for a, b, _ in k]
    if len(marks) < 3:
        return None
    # Drop the two outer margins, where another QSO could start or stop.
    bounds = np.asarray(marks).ravel()
    duration = np.diff(bounds)
    if duration.min() < 0 or bounds[0] < 0 or bounds[-1] > len(pcm) + 1:
        raise ValueError("Invalid mark timing")
    q = np.partition(duration, len(duration) // 5)[len(duration) // 5]
    width = 68 if q < 104 else 104 if q < 160 else 160
    if width > len(pcm):
        return None
    mid = ((bounds[:-1] + bounds[1:] - width) // 2).clip(0, len(pcm) - width)
    samples = np.lib.stride_tricks.sliding_window_view(pcm, width)[mid]
    watts = abs(rfft(samples * WINDOWS[width], n=512, axis=1)[:, 15:80]) ** 2
    down = watts[::2]
    up = watts[1::2]
    center = int(abs(FREQ - pitch).argmin())
    level = np.median(down[:, center])
    if level <= 0 or np.median(up[:, center]) > 0.44 * level:
        return None
    # The offset must be resolved by this particular aperture. Separate
    # persistent neighbors from energy that only appears in the gaps.
    away = abs(FREQ - pitch) >= 1.30 * 8000 / width
    floor = level * 0.02
    on = np.median(down, axis=0)
    off = np.median(up, axis=0)
    candidate = away & (off >= 0.11 * level) & (off >= 4 * (on + floor * 0.1))
    if not candidate.any():
        return None
    peak = int(np.argmax(candidate * off))
    rel = off[peak] / level
    gap = (up[:, peak] > 0.15 * off[peak]) & (up[:, peak] > up[:, center] * 1.6 * rel)
    key = (down[:, center] > 0.15 * level) & (down[:, center] * rel > down[:, peak] * 1.6)
    a = float(np.mean(gap))
    b = float(np.mean(key))
    if min(a, b) < 0.72:
        return None
    return dict(
        marks=len(marks),
        width=width,
        gap_fraction=round(a, 4),
        mark_fraction=round(b, 4),
        delta_hz=round(float(FREQ[peak] - pitch), 2),
        relative_db=round(float(10 * np.log10(rel)), 2),
        contrast_db=round(float(10 * np.log10(off[peak] / (on[peak] + floor * 0.1))), 2),
        trigger=bool(a >= 0.85 and b >= 0.85),
    )


def audit(root, name, local=False):
    folder = root if local else root / "review" / "dec12" / "accepted"
    prefix = "" if local else name + "-"
    lock = folder / (prefix + "lock.json")
    meta = load_json(lock)
    files = {k: folder / (prefix + k + ".jsonl.gz") for k in ("catalog", "evidence")}
    if any(digest(p) != meta[k] for k, p in files.items()):
        raise ValueError("Changed catalog or timing")
    evidence = read_line(files["evidence"])
    counts = Counter()
    examples = []
    for r in read_line(files["catalog"]):
        for c in r["clips"]:
            g = next(evidence)
            if (
                any(c[k] != g[k] for k in ("id", "pcm_sha256"))
                or r["sample_rate"] != 8000
                or g["guide"]["relative"] is not True
            ):
                raise ValueError("Unmatched clip")
            x = np.frombuffer(benchmark.clip_audio(root, r, c), "<i2")
            result = inspect(x, g["guide"]["pitch"], g["guide"]["edges"])
            counts["checked"] += 1
            counts["three_marks"] += sum(map(len, g["guide"]["edges"])) >= 3
            if result is not None:
                counts["strong"] += int(result["trigger"])
                counts["possible"] += 1
                examples.append(dict(id=c["id"], **result))
    if next(evidence, None) is not None or counts["checked"] != sum(
        v["clips"] for v in meta["split"].values()
    ):
        raise ValueError("Incomplete check")
    return dict(lock=digest(lock), counts=counts, examples=examples)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--parts", nargs="+", default=["local"])
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    results = {}
    for name in args.parts:
        result = audit(args.root, name, args.parts == ["local"])
        results[name] = result
        print(name, result["counts"], flush=True)
        write(args.out, dict(script=digest(Path(__file__)), results=results))
