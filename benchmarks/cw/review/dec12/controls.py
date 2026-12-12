"""Anonymous seeded positives and distractors. These never enter the real catalog or model training."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path

import numpy as np
from scipy import ndimage, signal

from ...measure import CODES
from .survey import AUDIO, save_wave


def keying(rng, count, wpm, jitter):
    unit = 1.2 / wpm
    text = rng.choice(list("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"), 300)
    y = np.zeros(count)
    cursor = rng.uniform(0.5, 4)
    records = []
    dash = rng.uniform(2.75, 3.3)
    ratio = rng.uniform(0.92, 1.1)
    word = False
    for letter in text:
        marks = []
        for mark in CODES[letter]:
            end = cursor + (1 if mark == "." else dash) * unit * np.clip(
                rng.normal(1, jitter), 0.48, 1.62
            )
            marks.append((round(cursor, 5), round(end, 5)))
            cursor = end + unit * ratio * np.clip(rng.normal(1, jitter), 0.56, 1.75)
        if cursor > count / AUDIO - 0.45:
            break
        for a, b in marks:
            y[round(a * AUDIO) : round(b * AUDIO)] = 1
        records.append(dict(symbol=str(letter), marks=marks, word_before=word))
        word = bool(rng.random() < 0.21)
        cursor = end + (7 if word else 3) * unit * ratio * np.clip(rng.normal(1, jitter), 0.69, 1.3)
    return ndimage.gaussian_filter1d(y, rng.uniform(0.00075, 0.0024) * AUDIO), records


def generate(index, params):
    wpm, snr, jitter, kind = params
    rng = np.random.default_rng([405129, index])
    count = 40 * AUDIO
    t = np.arange(count) / AUDIO
    noise = rng.normal(0, 1, count)
    level = 10 ** (snr / 20) * np.sqrt(2 * 250 * 2 / AUDIO)
    hz = 700 + rng.uniform(-3, 3)
    phase = 2 * np.pi * t * hz + rng.uniform(0, 2 * np.pi)
    fade = 1 + rng.uniform(0.05, 0.57) * np.sin(2 * np.pi * rng.uniform(0.11, 1.4) * t)
    audio = noise.copy()
    keys = []
    if kind == "cw":
        code, keys = keying(rng, count, wpm, jitter)
        audio += level * fade * code * np.cos(phase + 0.65 * np.sin(2 * np.pi * t * 0.38))
    if kind == "steady":
        audio += level * fade * np.cos(phase)
    if kind == "fsk":
        f = rng.choice([0.0, 170.0], int(count / 176) + 1)
        audio += level * fade * np.cos(phase + 2 * np.pi * np.cumsum(np.repeat(f, 176)[:count]) / AUDIO)
    if kind == "impulse":
        selector = rng.choice(count, 210, replace=False)
        audio[selector] += rng.normal(0, 125, len(selector))
    if kind == "qrm" or (kind == "cw" and rng.random() < 0.33):
        other, _ = keying(rng, count, rng.uniform(12, 45), 0.025)
        delta = rng.uniform(45, 179) * rng.choice([-1, 1])
        audio += level * (1 if kind == "qrm" else 0.43) * other * np.cos(phase + 2 * np.pi * delta * t)
    audio = signal.sosfiltfilt(
        signal.butter(5, [455, 945], btype="bandpass", fs=AUDIO, output="sos"), audio
    )
    pcm = np.rint(audio * 28800 / np.max(abs(audio))).astype("<i2").tobytes()
    ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
    return pcm, dict(
        id=ident, seed=index, type=kind, wpm=wpm, snr=snr, jitter=jitter, hz=round(hz, 4), keys=keys
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    targets = (
        list(
            itertools.product(
                [5, 9, 14, 20, 27, 35, 45, 55, 65],
                [-8, -5, -2, 1, 5, 12, 24],
                [0.015, 0.085, 0.18],
                ["cw"],
            )
        )
        * 4
    )
    controls = (
        list(itertools.product([22], [2, 10, 22], [0], ["steady", "impulse", "fsk", "noise", "qrm"]))
        * 28
    )
    folder = args.out / "blind/audio"
    folder.mkdir(exist_ok=True, parents=True)
    with (args.out / "controls.jsonl").open("w", encoding="utf8") as sink:
        for index, params in enumerate(targets + controls):
            pcm, row = generate(index, params)
            path = folder / (row["id"] + ".wav")
            tmp = path.with_suffix(".control")
            save_wave(tmp, pcm)
            tmp.replace(path)
            print(json.dumps(row, separators=(",", ":")), file=sink)
    print(len(targets), len(controls))


if __name__ == "__main__":
    main()
