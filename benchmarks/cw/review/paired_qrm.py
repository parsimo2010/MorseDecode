"""Replay audited field clips with a second keyed station at three relative levels.

Run from the checkout with python -m benchmarks.cw.review.paired_qrm.
"""

import csv
from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy import signal

from benchmarks.cw import benchmark
from benchmarks.cw.measure import CODES
from tests.recordings import field_runner


def competing_signal(clip, samples, rate):
    target = clip["measurements"]["tone_hz"]
    pitch = target + 120 if target < 700 else target - 120
    t = np.arange(len(samples)) / rate
    window = np.hanning(round(0.025 * rate))
    baseband = samples * np.exp(-2j * np.pi * target * t)
    envelope = 2 * abs(signal.fftconvolve(baseband, window / window.sum(), mode="same"))
    off, on = np.percentile(envelope**2, [20, 80])
    amplitude = np.sqrt(on - off)

    # Repeat the interfering message at a clip-specific speed and starting position.
    words = "CQ DE K4NX K4NX TEST 5NN TU".split()
    marks = {".": "1", "-": "111"}
    letters = {char: "0".join(marks[m] for m in CODES[char]) for word in words for char in word}
    cycle = "0000000".join("000".join(letters[c] for c in word) for word in words) + "0000000"
    seed = sha256(clip["id"].encode()).digest()
    wpm = 18 + seed[0] % 15
    unit = np.floor(t * wpm / 1.2).astype(int) + int.from_bytes(seed[1:3], "big")
    keyed = np.frombuffer(cycle.encode(), dtype="u1")[unit % len(cycle)] - ord("0")
    ramp = np.hanning(round(0.006 * rate))
    shaped = signal.convolve(keyed, ramp / ramp.sum(), mode="same")
    return amplitude * shaped * np.sin(2 * np.pi * pitch * t)


def main():
    with Path(__file__).with_name("qrm-audit.csv").open(encoding="utf-8", newline="") as stream:
        controls = {r["id"] for r in csv.DictReader(stream)
                    if r["selection"] == "sample" and r["status"] == "none detected"}
    gains = {"no added station": 0, "6 dB weaker": 10**(-6 / 20),
             "equal level": 1, "6 dB stronger": 10**(6 / 20)}
    totals = {name: [0, 0, 0, 0] for name in gains}
    with field_runner() as decode:
        for recording in benchmark.corpus()["recordings"]:
            rate = recording["sample_rate"]
            for clip in recording["clips"]:
                if clip["id"] not in controls:
                    continue
                pcm = benchmark.clip_audio(benchmark.HERE, recording, clip)
                samples = np.frombuffer(pcm, dtype="<i2").astype(float)
                other = competing_signal(clip, samples, rate)
                # Identical gain for all four copies of this clip, with room for the loudest mix.
                peak_bound = np.max(abs(samples)) + max(gains.values()) * np.max(abs(other))
                scale = min(1, 32767 / peak_bound)
                for name, gain in gains.items():
                    mixed = np.rint(scale * (samples + gain * other)).astype("<i2")
                    result = decode(rate, mixed.tobytes(), clip["text"])["current"]
                    score = benchmark.score_text(clip["text"], result["text"])
                    counts = totals[name]
                    counts[0] += 1
                    counts[1] += score["characters"]
                    counts[2] += score["edits"]
                    counts[3] += score["edits"] == 0
    for name, (clips, chars, edits, exact) in totals.items():
        print(f"{name:17} {edits}/{chars} character edits, {exact}/{clips} exact clips")


if __name__ == "__main__":
    main()
