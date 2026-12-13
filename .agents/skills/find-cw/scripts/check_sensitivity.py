"""Reproducible matched CW injections into disposable copies of training backgrounds."""

import argparse
import itertools
import json
import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cw_search as dsp
import numpy as np
from find_cw import (
    RATE,
    channelized,
    check_registry,
    detect,
    prepare,
    slices,
    store_json,
)
from scipy import ndimage, signal

# A variety of short and long symbols. The order is independent of sender speed.
PATTERNS = (
    "..",
    "-",
    "..-",
    "--.",
    "..-.",
    ".--.",
    "--..",
    ".--",
    "...-",
    "-..",
    "--",
    "...",
    "....",
    "-.-",
    ".-.",
    ".-",
    "-.",
    "-...",
    "-..-",
    "..--..",
    "-----",
)
STYLES = ("regular", "bug", "swing", "hesitation", "erratic", "abrupt")
SPEEDS = (3, 6, 13, 32, 55, 78, 96)
LEVELS = (-14, -11, -8, -5, -2, 4)
DURATIONS = (6, 24)


def template(rng, speed, duration, style):
    """Return defined mark edges. Longer gaps and cut messages are intentional."""
    if style not in STYLES:
        raise ValueError("Unknown timing")
    marks = []
    t = 0.0
    i = 0
    while t < duration:
        unit = 1.2 / speed
        if style == "abrupt":
            unit *= 0.72 if t < duration * 0.45 else 1.46
        if style == "swing":
            unit *= 1 + 0.23 * math.sin(i * math.pi / 3)
        pattern = PATTERNS[int(rng.integers(len(PATTERNS)))]
        for j, key in enumerate(pattern):
            width = (3 if key == "-" else 1) * unit
            gap = unit
            if style == "erratic":
                width *= rng.uniform(0.59, 1.49)
                gap *= rng.uniform(0.43, 1.8)
            elif style == "bug" and key == "-":
                width *= rng.uniform(0.58, 1.5)
                gap *= rng.uniform(0.58, 1.5)
            elif style == "hesitation" and rng.random() < 0.19:
                gap *= rng.uniform(2.2, 3.8)
            else:
                width *= rng.uniform(0.974, 1.026)
                gap *= rng.uniform(0.976, 1.024)
            marks.append([t, min(duration, t + width)])
            t += width
            if t >= duration:
                break
            t += gap if j + 1 < len(pattern) else (3 if rng.random() < 0.75 else 7) * unit
        if style == "hesitation" and rng.random() < 0.4:
            t += unit * rng.uniform(2, 11)
        i += 1
    return marks


def keyed(rng, speed, duration, style, rate=8000):
    """Key-down reference power is one before fading and edge smoothing."""
    env = np.zeros(round(rate * duration), dtype="f")
    marks = template(rng, speed, duration, style)
    for a, b in marks:
        env[round(rate * a) : round(rate * b)] = 1
    t = np.arange(len(env)) / rate
    drift = rng.uniform(-6, 6)
    phase = 2 * np.pi * (0.5 * drift * (t * t / duration - t) + 0.13 * np.sin(2 * np.pi * t * 0.18))
    gain = 1 + 0.58 * np.sin(2 * np.pi * t * rng.uniform(0.15, 0.9) + rng.uniform(0, 2 * np.pi))
    z = ndimage.gaussian_filter1d(env, rate * 0.00165) * gain * np.exp(1j * phase)
    return (
        signal.resample_poly(z.astype("F"), RATE // rate, 1),
        len(marks),
        round(drift, 3),
    )


def stages(x, threshold, center, lo, hi, drift_pass=False):
    _, n, candidates, _ = detect(x, threshold, drift_pass=drift_pass)
    return [(k / n, stage) for k, _, _, stage in candidates if lo <= center + k / n < hi]


def check_job(job):
    root, path, src, idx, params, seed, threshold, *options = job
    rng = np.random.default_rng([seed, idx])
    train = [(a, b) for a, b, role in src["partition"] if role == "train" and b - a >= 40 * src["rate"]]
    a, b = train[int(rng.integers(len(train)))]
    center, lo, hi = slices(src)[int(rng.integers(len(slices(src))))]
    ch = int(rng.choice(src["streams"]))
    begin = int(
        rng.integers(
            math.ceil(a * RATE / src["rate"]),
            math.floor(b * RATE / src["rate"]) - 40 * RATE + 1,
        )
    )
    x = channelized(path, src, root, ch, center, begin, begin + 40 * RATE)
    if len(x) != 40 * RATE:
        raise ValueError("Incomplete background")
    base = stages(x, threshold, center, lo, hi, *options)
    freq, power = signal.welch(x, RATE, nperseg=12000, return_onesided=False)
    # Keep stations separated by at least 600 Hz and outside the receiver skirts.
    width = hi - lo
    if width < 750 * len(params):
        raise ValueError("Not enough receiver bandwidth")
    rows = []
    offsets = (
        lo - center + (np.arange(len(params)) + rng.uniform(0.4, 0.6, len(params))) * width / len(params)
    )
    for hz, (speed, level, style, seconds) in zip(offsets, params, strict=True):
        y, count, drift = keyed(rng, speed, seconds, style)
        start = int(rng.integers(0, len(x) - len(y) + 1))
        noise = 250 * np.median(power[abs(freq - hz) < 250])
        if noise <= 1e-18:
            raise ValueError("Unmeasurable background")
        t = np.arange(len(y)) / RATE
        tone = y * math.sqrt(noise * 10 ** (level / 10)) * np.exp(2j * np.pi * hz * t)
        if src["mode"] == "audio":
            # Real receiver PCM has both sidebands. Preserve positive-frequency
            # amplitude against the two-sided noise estimate above.
            tone = 2 * tone.real
        x[start : start + len(y)] += tone
        rows.append(
            dict(
                tile=idx,
                channel=ch,
                begin=begin,
                center=center,
                source=src["sha256"],
                offset_hz=round(center + hz, 5),
                start=start,
                speed=speed,
                snr=level,
                style=style,
                seconds=seconds,
                marks=count,
                drift_hz=drift,
            )
        )
    augmented = stages(x, threshold, center, lo, hi, *options)
    for row, hz in zip(rows, offsets, strict=True):
        row["background"] = any(abs(z - hz) <= 10 for z, _ in base)
        if options and options[0]:
            row["initial_background"] = any(s != "drift" and abs(z - hz) <= 10 for z, s in base)
        row["first_hit"] = next((stage for z, stage in augmented if abs(z - hz) <= 10), None)
    return rows


def summarize(rows):
    totals = defaultdict(Counter)
    for r in rows:
        for key in (
            "all",
            f"SNR {r['snr']}",
            f"WPM {r['speed']}",
            r["style"],
            f"{r['seconds']}s/{r['snr']}dB",
        ):
            s = totals[key]
            hit = r["first_hit"] is not None
            s.update(
                trials=1,
                hit=int(hit),
                unmodified=int(r["background"]),
                free=int(not r["background"]),
                free_hit=int(hit and not r["background"]),
            )
            if hit:
                s[r["first_hit"]] += 1
    return dict(totals)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--stations", type=int, default=5)
    p.add_argument("--threshold", type=float, default=0.95)
    p.add_argument("--drift-pass", action="store_true", help="Include coherent drift trials")
    p.add_argument("--seed", type=int, default=276501)
    p.add_argument("--cache", type=Path, help="Finder output folder for sources above 48 kHz")
    args = p.parse_args()
    if args.output.exists() or args.output.with_suffix(".partial").exists():
        p.error("Choose a fresh output path outside the survey")
    if min(args.workers, args.repeats, args.stations) < 1 or args.threshold <= 0:
        p.error("Invalid study size")
    entries = json.loads(args.manifest.read_bytes())
    folder = args.source.parent if args.source.is_file() else args.source
    pool = []
    for src in entries:
        if args.source.is_file() and args.source.name != src["file"]:
            continue
        if not any(role == "train" and b - a >= 40 * src["rate"] for a, b, role in src["partition"]):
            continue
        check_registry(src)
        path = folder / src["file"]
        if dsp.digest(path) != src["sha256"]:
            raise ValueError("Original changed")
        if src["rate"] > RATE and not args.cache:
            p.error("Provide channelizer cache")
        prepare(path, src, args.cache)
        pool.append((path, src))
    if not pool:
        p.error("No explicitly designated train background at least 40 seconds long")
    params = list(itertools.product(SPEEDS, LEVELS, STYLES, DURATIONS)) * args.repeats
    np.random.default_rng(args.seed).shuffle(params)
    jobs = [
        (
            args.cache,
            *pool[i % len(pool)],
            i,
            params[a : a + args.stations],
            args.seed,
            args.threshold,
            args.drift_pass,
        )
        for i, a in enumerate(range(0, len(params), args.stations))
    ]
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as process:
        for i, r in enumerate(process.map(check_job, jobs), 1):
            rows.extend(r)
            if i % 10 == 0:
                print(i, len(jobs), summarize(rows)["all"], flush=True)
    report = dict(
        manifest=dsp.digest(args.manifest),
        seed=args.seed,
        repeats=args.repeats,
        stations=args.stations,
        threshold=args.threshold,
        tolerance_hz=10,
        groups=summarize(rows),
        rows=rows,
    )
    if len(rows) != len(params):
        raise ValueError("Missing trials")
    if args.drift_pass:
        report["initial_groups"] = summarize(
            [
                dict(
                    r,
                    background=r["initial_background"],
                    first_hit=None if r["first_hit"] == "drift" else r["first_hit"],
                )
                for r in rows
            ]
        )
    store_json(args.output, report)
    print(report["groups"]["all"])


if __name__ == "__main__":
    main()
