"""Additional anonymous simulated reader challenges. No production model or field labels."""

import argparse
import hashlib
import itertools
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import signal

from .controls import generate, keying
from .irregular import irregular
from .survey import AUDIO, save_wave


def draw(job):
    directory, seed, params = job
    wpm, snr, style, width = params
    if style in ("steady", "impulse", "qrm", "noise", "fsk"):
        pcm, row = generate(seed, (wpm, snr, 0, style))
        row["width"] = 490
    else:
        rng = np.random.default_rng([4501, seed])
        n = AUDIO * 40
        t = np.arange(n) / AUDIO
        if style in ("regular", "free"):
            env, keys = keying(rng, n, wpm, 0.025 if style == "regular" else 0.155)
        else:
            env, keys = irregular(rng, wpm, style, 26)
        noise = rng.normal(0, 1, n)
        level = 10 ** (snr / 20) * np.sqrt(2 * 250 * 2 / AUDIO)
        hz = 700 + rng.uniform(-6, 6)
        drift = rng.uniform(-0.11, 0.11)
        phase = 2 * np.pi * (hz * t + drift / 2 * t**2) + rng.uniform(0, 2 * np.pi)
        # Mix oscillator wander, varying fades and a separate character-to-character phase case.
        fades = 1 + rng.uniform(0.12, 0.7) * np.sin(2 * np.pi * rng.uniform(0.085, 1.1) * t)
        phase += rng.uniform(0.1, 1.2) * np.sin(2 * np.pi * rng.uniform(0.08, 0.71) * t)
        reset = rng.random() < 0.18
        if reset:
            for k in keys:
                a = max(0, round((k["marks"][0][0] - 0.004) * AUDIO))
                b = round((k["marks"][-1][1] + 0.004) * AUDIO)
                phase[a:b] += rng.uniform(-np.pi, np.pi)
        x = noise + level * fades * (env * np.exp(1j * phase)).real
        neighbor = None
        if rng.random() < 0.39:
            other, _ = keying(rng, n, rng.uniform(10, 50), 0.05)
            delta = rng.uniform(32, min(190, 0.49 * width)) * rng.choice([-1, 1])
            diff = rng.uniform(-8, 8)
            neighbor = [float(delta), float(diff)]
            x += level * 10 ** (diff / 20) * other * np.cos(2 * np.pi * (hz + delta) * t)
        sos = signal.butter(
            6, [700 - width / 2, 700 + width / 2], btype="bandpass", fs=AUDIO, output="sos"
        )
        x = signal.sosfiltfilt(sos, x)
        pcm = np.rint(x * (29000 / np.max(abs(x)))).astype("<i2").tobytes()
        row = dict(
            seed=seed,
            type="cw",
            snr=snr,
            wpm=wpm,
            style=style,
            keys=keys,
            width=width,
            hz=float(hz),
            drift=drift,
            reset=bool(reset),
            neighbor=neighbor,
        )
    ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
    row["id"] = ident
    save_wave(directory / "audio" / (ident + ".wav"), pcm)
    return row


def design():
    for speed, level, mode, width in itertools.product(
        (5, 9, 16, 23, 31, 43, 55, 68, 80),
        (-8, -5, -2, 1, 5, 12, 23),
        ("regular", "free", "swing", "hesitation", "bug", "erratic"),
        (184, 240, 450),
    ):
        yield speed, level, mode, width
    for _ in range(15):
        yield from itertools.product(
            (22,), (1, 10, 23), ("qrm", "steady", "noise", "fsk", "impulse"), (490,)
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--first", type=int, required=True)
    p.add_argument("--cycles", type=int, default=1)
    args = p.parse_args()
    folder = args.directory
    (folder / "audio").mkdir(exist_ok=False, parents=True)
    jobs = [(folder, i, par) for i, par in enumerate(list(design()) * args.cycles, start=args.first)]
    with (folder / "truth.jsonl").open("wb") as f, ProcessPoolExecutor(args.workers) as pool:
        for row in pool.map(draw, jobs, chunksize=4):
            f.write((json.dumps(row, separators=(",", ":")) + "\n").encode())
    sha = hashlib.sha256((folder / "truth.jsonl").read_bytes()).hexdigest()
    (folder / "ready").write_bytes((str(len(jobs)) + " " + sha + "\n").encode())
    print(len(jobs), sha, flush=True)


if __name__ == "__main__":
    main()
