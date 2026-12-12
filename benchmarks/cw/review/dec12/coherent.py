"""Clock-free phase-sensitive review views for testing recovery of faint carriers.

Estimate slow changes of carrier frequency by local spectral continuity, then
rotate a complex channel and project it on a separately integrated local
reference. No Morse templates, nominal message speeds or labeled intervals
enter the transform. Preserve sample clock and restore observed phase.
"""

import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft, ndimage, signal

from .consensus import Evidence, samples
from .coverage import compressed, write_line
from .survey import save_wave


def track(z, step=400):
    """Symmetric 2.8 s aperture, with 0.4 s hops and a bounded drift prior."""
    width = 2800
    count = 1 + (len(z) - 1) // step
    nfft = 4000
    span = 48
    indices = np.arange(-span, span + 1)
    window = np.hanning(width).astype("f")
    a = np.pad(z, (width // 2, width // 2))
    v = np.lib.stride_tricks.sliding_window_view(a, width)[::step][:count]
    ft = fft.fft(v * window, n=nfft, axis=-1)
    p = abs(ft[:, indices]) ** 2
    side = np.r_[-312:-164:8, 165:313:8]
    floor = np.maximum(1e-14, np.median(abs(ft[:, side]) ** 2, axis=1)) / 0.694
    db = 10 * np.log10(1 + p / floor[:, None])
    cost = np.maximum(0, np.minimum(24, db) - 3.9)
    hz = indices * 0.25
    # A transition can walk slowly or start over when a carrier reappears.
    jump = np.minimum(12, 0.76 * np.abs(np.subtract.outer(indices, indices)) ** 1.36)
    cost -= 0.065 * abs(hz)[None, :]
    score = cost[0]
    back = []
    for i in range(1, count):
        val = score[:, None] - jump
        prev = np.argmax(val, axis=0)
        score = cost[i] + val[prev, np.arange(len(hz))]
        back.append(prev)
    path = [int(score.argmax())]
    for prev in reversed(back):
        path.append(int(prev[path[-1]]))
    path = np.array(path[::-1])
    contrast = db[np.arange(count), path]
    positions = np.arange(count) * step
    t = np.arange(len(z))
    freq = np.interp(t, positions, hz[path])
    strength = np.interp(t, positions, contrast)
    return freq, strength, np.interp(t, positions, np.sqrt(floor / np.sum(window**2)))


def average(z, span):
    # Three moving averages have compact support and a smooth frequency response.
    width = int(round(2 * span)) | 1
    for _ in range(3):
        z = ndimage.uniform_filter1d(z, width, mode="nearest")
    return z


def enhance(x, variant):
    y = Evidence(x)
    z = y.base
    freq, strength, noise = track(z)
    phase = np.exp(2j * np.pi * np.cumsum(freq) * 0.001).astype("F")
    base = z * phase.conj()
    # Symmetric integration preserves mark times. Never re-key from estimated durations.
    ref = average(base, 88 if variant == "real" else 168)
    phase *= ref / np.maximum(1e-10, abs(ref))
    aligned = z * phase.conj()
    sigma = 6 if variant == "real" else 11
    smooth = ndimage.gaussian_filter1d(aligned, sigma)
    sd = noise * np.sqrt(0.5 / (2 * np.sqrt(np.pi) * sigma))
    # Retain clear negative fluctuations rather than turning them into additional pulses.
    if variant == "real":
        power = ndimage.gaussian_filter1d(np.maximum(smooth.real, 0), sigma * 1.4)
        weight = (power / (power + sd * 1.3 + 1e-12)) ** 1.6
        amp = np.maximum(0.055 * abs(smooth.imag), smooth.real - 0.53 * sd) * weight
    else:
        baseline = np.maximum(0, smooth.real - 0.51 * sd)
        sn = ndimage.uniform_filter1d(baseline, 41, mode="nearest") / (sd + 1e-12)
        weight = np.minimum(1, np.maximum(0.017, (sn + 0.08) / 2.15))
        amp = baseline * weight
    bb = (amp * phase).astype("F")
    up = signal.resample_poly(bb, 8, 1)
    if len(up) < len(x):
        up = np.pad(up, (0, len(x) - len(up)))
    y = (up[: len(x)] * np.exp(2j * np.pi * (700 / 8000) * np.arange(len(x)))).real
    pcm = np.rint(y * (28500 / max(abs(y).max(), 1e-10))).clip(-32768, 32767).astype("<i2").tobytes()
    return pcm, dict(
        peak=round(float(strength.max()), 3),
        integrated=round(float(strength.mean()), 3),
        frequency=np.round(np.percentile(freq, [5, 50, 95]), 3).tolist(),
    )


def convert(job):
    source, output, variant, ident = job
    x = samples(source / (ident + ".wav"), ident)
    pcm, stats = enhance(x, variant)
    key = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
    path = output / "blind/audio" / (key + ".wav")
    if not path.is_file():
        tmp = path.with_suffix(".partial")
        save_wave(tmp, pcm)
        tmp.replace(path)
    return dict(id=ident, view=key, variant=variant, **stats)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pack", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--ids", type=Path, required=True)
    ap.add_argument("--variant", choices=("real", "smooth"), default="real")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    (args.output / "blind/audio").mkdir(parents=True, exist_ok=True)
    with args.ids.open("rb") as f:
        keys = [json.loads(row)["id"] for row in f]
    if len(set(keys)) != len(keys):
        raise ValueError("Repeat input key")
    jobs = ((args.pack / "blind/audio", args.output, args.variant, k) for k in sorted(keys))
    with ProcessPoolExecutor(args.workers) as pool, compressed(args.output / "mapping.jsonl.gz") as dst:
        for i, row in enumerate(pool.map(convert, jobs, chunksize=4), 1):
            write_line(dst, row)
            if i % 200 == 0:
                print(i, len(keys), flush=True)
    (args.output / "blind/ready").write_text("complete\n")
    print("processed", len(keys), flush=True)


if __name__ == "__main__":
    main()
