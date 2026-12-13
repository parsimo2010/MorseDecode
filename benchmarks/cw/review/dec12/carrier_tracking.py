"""Blind retuning for two independent readers, using only anonymous receiver PCM."""

import argparse
import importlib.util
import wave
from pathlib import Path

import numpy as np
from scipy import fft
from scipy.ndimage import gaussian_filter1d

from .independent_copy import score

SR = 8000
PITCH = 700


def line(z):
    """Robust dechirp using a bank of linear frequency sweeps.

    The 40 s search uses 0.02 Hz/s spacing. Maximize a stack of
    short power spectra, suppressing isolated loud local oscillators.
    """
    length = 1024
    rate = 200
    t = (np.arange(len(z)) - len(z) / 2) / rate
    ext = length // 2
    slopes = np.linspace(-0.28, 0.28, 29, dtype="f")
    rotated = np.exp(-1j * np.pi * np.outer(slopes, t**2)).astype("F") * z
    frames = np.lib.stride_tricks.sliding_window_view(
        np.pad(rotated, ((0, 0), (ext, ext))), length, axis=1
    )[:, ::ext, :]
    taper = np.hanning(length).astype("f")
    count = 2048
    bins = np.arange(-112, 113)
    power = abs(fft.fft(frames * taper, count, axis=-1)[:, :, bins]) ** 2
    # Estimate a level from the other frequencies in each frame.
    norm = power / np.maximum(np.median(power, axis=-1, keepdims=True), 1e-10)
    evidence = np.log1p(norm * 0.24).mean(axis=1)
    f = bins * (rate / count)
    prior = 0.010 * abs(f)[None, :] + 0.19 * abs(slopes[:, None])
    i, j = np.unravel_index(np.argmax(evidence - prior), evidence.shape)
    mid = float(f[j])
    slope = float(slopes[i])
    if evidence[i, j] < 0.41:
        return np.zeros(2), np.array([0, len(z) - 1])
    offsets = mid + slope * t[[0, -1]]
    return np.clip(offsets, -12.0, 12.0), np.array([0, len(z) - 1])


def ridge(z):
    """Independent piecewise ridge estimation from overlapping local spectra.

    Carry a smooth frequency path across key-up gaps with a bounded
    first-difference penalty and a weak preference for the receiver center.
    """
    width = 440
    hop = 120
    size = 1024
    bins = np.arange(-59, 60)
    hz = bins * (200 / size)
    pad = width // 2
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(z, (pad, pad + hop)), width)[::hop]
    # Both signed baseband halves contribute to a common noise estimate.
    spectrum = abs(fft.fft(frames * np.hanning(width).astype("f"), size)) ** 2
    floor = np.median(np.concatenate([spectrum[:, -130:], spectrum[:, 1:131]], axis=1), axis=1)
    power = spectrum[:, bins] / np.maximum(floor[:, None], 1e-12)
    values = np.log1p(power * 0.28)
    # Keep a gradient near the peak even for strong carriers. Hard clipping
    # would create a plateau several bins wide on clean transmissions.
    excess = np.maximum(values - 0.36, -0.25)
    evidence = np.minimum(excess, 2.85) + 0.45 * np.maximum(0, excess - 2.85) - 0.013 * abs(hz)
    acc = evidence[0]
    back = np.zeros_like(evidence, dtype=np.int16)
    distances = np.arange(-4, 5)
    jumps = np.abs(distances) * 0.19 + distances**2 * 0.074
    for j in range(1, len(frames)):
        scores = (
            np.lib.stride_tricks.sliding_window_view(np.pad(acc, (4, 4), constant_values=-np.inf), 9)
            - jumps
        )
        back[j] = np.argmax(scores, axis=1) - 4
        acc = evidence[j] + scores.max(axis=1)
    indices = [int(acc.argmax())]
    for j in range(len(back) - 1, 0, -1):
        indices.append(indices[-1] + int(back[j, indices[-1]]))
    path = hz[indices[::-1]]
    return gaussian_filter1d(path, 0.8), np.arange(len(path)) * hop


def retune(pcm, side):
    """Correct frequency only, preserving pulse times and the original name."""
    if side not in ("r", "s"):
        raise ValueError("Unknown receiver")
    x = np.frombuffer(pcm, "<i2").astype("f")
    samples = len(x)
    if samples < 10400:
        return pcm, np.zeros(2), np.array([0, samples - 1])
    # Average one complex baseband sample per 5 ms for tracking.
    n = samples // 40
    lo = np.exp((-2j * np.pi * PITCH / SR) * np.arange(40)).astype("F")
    base = x[: n * 40].reshape(n, 40) @ lo
    base[1::2] *= -1
    offset, pos = (line if side == "r" else ridge)(base)
    pos = pos * 40 + 19.5
    if np.max(abs(offset)) < 0.02:
        return pcm, np.zeros_like(offset), pos
    # Analytic signal through the receiver passband. Zero pad for
    # quadrature at both ends so the two edges cannot wrap into one another.
    k = fft.next_fast_len(samples + 1600)
    z = fft.fft(np.pad(x, (800, k - samples - 800)))
    z[1 : (k + 1) // 2] *= 2
    z[k // 2 + 1 :] = 0
    analytic = fft.ifft(z)[800 : 800 + samples]
    f = np.interp(np.arange(samples), pos, offset)
    phase = (2 * np.pi / SR) * np.cumsum(f)
    out = analytic.real * np.cos(phase) + analytic.imag * np.sin(phase)
    scale = max(1, np.max(abs(out)) / 32760)
    return np.rint(out / scale).astype("<i2").tobytes(), offset, pos


def restore(record, offset, pos):
    for c in record["chars"]:
        center = (c["marks"][0][0] + c["marks"][-1][1]) * 0.5
        c["hz"] = round(c["hz"] + float(np.interp(center * SR, pos, offset)), 4)
    record["track"] = dict(frames=[float(v) for v in pos], shift=[round(float(v), 5) for v in offset])
    return record


def load_reader(side, method):
    base = "m" if side == "r" else "n"
    spec = importlib.util.spec_from_file_location("offline_" + base, method / "reader.py")
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    return reader


def read(reader, side, path):
    with wave.open(str(path), "rb") as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth()) != (SR, 1, 2):
            raise ValueError("Unexpected anonymous WAV")
        pcm = f.readframes(f.getnframes())
    z, freq, times = retune(pcm, side)
    row = reader.row(path.stem, reader.events(z)) if side == "r" else reader._pcm_row(path.stem, z)
    return restore(row, freq, times)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("side", choices=("r", "s"))
    p.add_argument("method", type=Path, help="Isolated wrapper around one frozen reading method")
    p.add_argument("audio", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--expect", type=int, required=True)
    p.add_argument("--match")
    a = p.parse_args()
    score(a.audio, a.output, a.method, a.side, a.workers, a.expect, a.match)


if __name__ == "__main__":
    main()
