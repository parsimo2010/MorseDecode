"""Clock-free survey controls with known marks, extreme hand timing and fading. No field labels."""

import argparse
import hashlib
import itertools
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from ...measure import CODES
from .burst import bursts, incremental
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
    render,
    save_wave,
)
from .transients import proposals

STYLES = ["bug", "hesitation", "swing", "erratic"]


def irregular(rng, wpm, style, duration):
    start = rng.uniform(2, 36 - duration)
    limit = start + duration
    unit = 1.2 / wpm
    cursor = start
    text = rng.choice(list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"), 350)
    env = np.zeros(40 * AUDIO, "f")
    keys = []
    word = False
    index = 0
    speed = 1.0
    for i, symbol in enumerate(text):
        speed = np.clip(0.75 * speed + 0.25 + rng.normal(0, 0.18), 0.5, 1.75)
        if style == "swing":
            speed = 1 + 0.43 * np.sin(0.75 * i)
        u = unit * speed
        marks = []
        for code in CODES[symbol]:
            index += 1
            if style == "bug":
                mark = unit * rng.uniform(0.91, 1.05) if code == "." else unit * rng.uniform(1.65, 5.65)
                gap = rng.uniform(0.5, 1.2) * unit
            elif style == "hesitation":
                mark = u * (1 if code == "." else 3) * rng.uniform(0.85, 1.28)
                gap = u * rng.uniform(0.55, 1.48)
                if rng.random() < 0.09:
                    gap += u * rng.uniform(0.9, 2.2)
            elif style == "swing":
                weight = [-0.22, 0.15, 0.36, -0.1][index % 4]
                mark = u * ((1 if code == "." else 3) + weight)
                gap = u * (1 - weight) * rng.uniform(0.9, 1.2)
            else:
                mark = u * (1 if code == "." else 3) * rng.uniform(0.49, 1.62)
                gap = u * rng.uniform(0.39, 1.8)
            end = cursor + max(0.009, mark)
            marks.append([round(cursor, 6), round(end, 6)])
            cursor = end + max(0.008, gap)
        if end > limit:
            break
        for a, b in marks:
            env[round(a * AUDIO) : round(b * AUDIO)] = 1
        keys.append(dict(symbol=str(symbol), word_before=word, marks=marks))
        word = bool(rng.random() < 0.2)
        lag = (
            rng.uniform(0.75, 1.62)
            if style != "hesitation"
            else rng.uniform(1.0, 2.3) * (2 if rng.random() < 0.2 else 1)
        )
        cursor = end + u * (7 if word else 3) * lag
    t = np.arange(len(env)) / AUDIO
    gain = 1 + 0.57 * np.sin(2 * np.pi * rng.uniform(0.17, 0.95) * t + 2.0)
    drift = 0.014 * t**2 + 0.3 * np.sin(2 * np.pi * 0.18 * t)
    return (ndimage.gaussian_filter1d(env, 0.0019 * AUDIO) * gain * np.exp(2j * np.pi * drift)).astype(
        "F"
    ), keys


def trial(job):
    i, src, params, folder, out = job
    rng = np.random.default_rng([181973, i])
    first = int(rng.integers(0, src["partition"][0][1] - 40 * RATE))
    x = block(folder, src, first, first + 40 * RATE)
    freq, psd = signal.welch(x, RATE, nperseg=12000, return_onesided=False)
    offsets = np.linspace(-21300, 21300, len(params)) + rng.uniform(-950, 950, len(params))
    t = np.arange(len(x)) / RATE
    rows = []
    for j, (hz, (wpm, snr, style, seconds)) in enumerate(zip(offsets, params)):
        wpm, snr, seconds = int(wpm), int(snr), int(seconds)
        noise = 250 * np.median(psd[abs(freq - hz) < 250])
        y, keys = irregular(rng, wpm, style, seconds)
        if not keys:
            continue
        x += (
            np.sqrt(noise * 10 ** (snr / 10))
            * signal.resample_poly(y, 6, 1)
            * np.exp(2j * np.pi * hz * t)
        )
        rows.append(
            dict(
                tile=i,
                station=j,
                wpm=wpm,
                snr=snr,
                style=style,
                seconds=seconds,
                hz=float(hz),
                source=src["sha256"],
                start=first,
                keys=keys,
            )
        )
    spectrum, n = fft_block(x)
    primary, seen, tracks = [], [], []
    for hz, score, peak in peaks(x):
        k = locate(spectrum, n, hz)
        tracks.append([hz, score, peak, k, None])
        if any(abs(k - p) < 10 * n for p in seen):
            continue
        seen.append(k)
        if plausible(morphology(baseband(spectrum, n, k, GRID)[: 40 * GRID])):
            primary.append(k)
    deep = [
        k for k, score, grid in weak_peaks(x, spectrum, n) if all(abs(k - p) > 9 * n for p in primary)
    ]
    more, extra = proposals(
        x,
        n,
        dict(channels=[dict(k=k) for k in primary], peaks=tracks),
        dict(channels=[dict(k=k) for k in deep]),
    )
    additional = [k for k, score, hz in extra]
    four = primary + deep + additional
    four = four + [k for k, _ in incremental(bursts(x, 0.95), four, n, 0.95)]
    for row in rows:
        center = row["hz"]
        for mode, centers in zip(
            ("primary", "both", "all", "four"),
            (primary, primary + deep, primary + deep + additional, four),
        ):
            row[mode] = bool(any(abs(k / n - center) <= 10 for k in centers))
        # Include every seeded example in the read test, whether the detector found it or not.
        pcm, _ = render(spectrum, n, round(n * center), 40 * AUDIO, width=184)
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        row["id"] = ident
        target = out / "transient/blind/audio" / (ident + ".wav")
        tmp = target.with_suffix(".control")
        save_wave(tmp, pcm)
        tmp.replace(target)
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=3)
    args = p.parse_args()
    (args.out / "transient/blind/audio").mkdir(parents=True, exist_ok=True)
    sources = [
        s
        for s in json.loads(REGISTRY.read_bytes())
        if s["partition"][0][2] == "train" and s["partition"][0][1] > RATE * 180
    ]
    params = (
        list(itertools.product([6, 10, 16, 27, 41, 60], [-11, -8, -5, -2, 1, 5, 12], STYLES, [8, 28]))
        * 2
    )
    np.random.default_rng(136945).shuffle(params)
    jobs = [
        (i, sources[i % len(sources)], part, args.input, args.out)
        for i, part in enumerate(np.array_split(params, 56))
    ]
    with ProcessPoolExecutor(args.workers) as pool:
        rows = [row for group in pool.map(trial, jobs) for row in group]
    (args.out / "transient/controls.jsonl").write_bytes(
        ("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)).encode()
    )
    for style in STYLES:
        subset = [r for r in rows if r["style"] == style]
        print(style, len(subset), {k: sum(r[k] for r in subset) for k in ("primary", "both", "all")})


if __name__ == "__main__":
    main()
