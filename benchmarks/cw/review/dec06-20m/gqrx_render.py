"""Replay the Gqrx rescan's receiver renders directly from native IQ."""

from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import fft, signal

RATE = 8000


@lru_cache(maxsize=10)
def raw_iq(path):
    return np.memmap(path, mode="r", dtype="<c8")


def padded_block(source, start, end):
    result = np.zeros(end - start, dtype="c8")
    a, b = max(0, start), min(end, len(source))
    if a < b:
        result[a - start:b - start] = source[a:b]
    return result


@lru_cache(maxsize=4)
def first_stage_bank(native_rate, native_center, rate, center, low, high):
    bins = fft.fftfreq(rate * 104 // 100, 1 / rate) + center
    full_size = native_rate * 104 // 100
    indices = np.rint((bins - native_center) * (full_size / native_rate)).astype("int64") % full_size
    edge = np.clip(np.minimum(bins - low, high - bins) / 500, 0, 1)
    gain = ((0.5 - 0.5 * np.cos(np.pi * edge)) * (rate / native_rate)).astype("f4")
    return indices, gain


@lru_cache(maxsize=36)
def band_second(path, native_rate, native_center, recipe, second):
    """Reproduce one second of the November 29 normalized IQ intermediate."""
    rate, center, low, high, gain = recipe
    source = raw_iq(path)
    first = second * native_rate
    elapsed = min(native_rate, len(source) - first)
    if elapsed <= 0 or second < 0:
        return np.empty(0, dtype="<c8")
    margin = native_rate // 50
    block = padded_block(source, first - margin, first + native_rate + margin)
    spectrum = fft.fft(block, overwrite_x=True)
    indices, weights = first_stage_bank(native_rate, native_center, rate, center, low, high)
    band = fft.ifft(spectrum[indices] * weights, overwrite_x=True)
    count = (elapsed * rate + native_rate - 1) // native_rate
    result = band[rate // 50:rate // 50 + count].astype("<c8", copy=True)
    result *= gain
    return result


def stage_input(path, native_rate, native_center, recipe, second):
    if not recipe:
        margin = native_rate // 50
        return padded_block(raw_iq(path), second * native_rate - margin,
                            (second + 1) * native_rate + margin)
    rate = recipe[0]
    margin = rate // 50
    block = np.zeros(rate + 2 * margin, dtype="c8")
    for neighbor, destination, cut in (
        (second - 1, 0, slice(-margin, None)),
        (second, margin, slice(None)),
        (second + 1, margin + rate, slice(None, margin)),
    ):
        source = band_second(path, native_rate, native_center, recipe, neighbor)[cut]
        if len(source):
            block[destination:destination + len(source)] = source
    return block


@lru_cache(maxsize=40)
def second_stage_spectrum(path, native_rate, native_center, recipe, second):
    block = stage_input(path, native_rate, native_center, recipe, second)
    return fft.fft(block, overwrite_x=True, workers=2)


def channel_baseband(path, native_rate, native_center, recipe, target, first, last):
    rate, center = recipe[:2] if recipe else (native_rate, native_center)
    frequency = target - center
    coarse = round(frequency * 1.04) / 1.04
    grid = fft.fftfreq(RATE * 104 // 100, 1 / RATE)
    indices = np.rint((grid + coarse) * 1.04).astype(int) % (rate * 104 // 100)
    edge = np.clip((3960 - abs(grid)) / 480, 0, 1)
    gain = ((0.5 - 0.5 * np.cos(np.pi * edge)) * RATE / rate).astype("f")
    result = []
    for second in range(first // RATE, (last - 1) // RATE + 1):
        source = second_stage_spectrum(path, native_rate, native_center, recipe, second)
        z = fft.ifft(source[indices] * gain, overwrite_x=True)[RATE // 50:RATE // 50 + RATE]
        a = max(0, first - second * RATE)
        b = min(RATE, last - second * RATE)
        time = second + np.arange(a, b) / RATE
        phase = coarse * (second - 0.02) % 1 + (frequency - coarse) * time
        result.append(z[a:b] * np.exp(-2j * np.pi * phase))
    return np.concatenate(result)


def receiver_filter(z, start, width, pitch, shift, method, shape):
    time = (start + np.arange(len(z))) / RATE
    if method == "butterworth":
        f = fft.fftfreq(len(z), 1 / RATE)
        response = 1 / np.sqrt(1 + (abs(f - shift) / (width / 2)) ** (2 * shape))
        z = fft.ifft(fft.fft(z) * response)
    else:
        taps = signal.firwin(shape, width / 2, window=method, fs=RATE)
        shifted = taps * np.exp(2j * np.pi * shift * (np.arange(shape) - shape // 2) / RATE)
        z = signal.fftconvolve(z, shifted, mode="same")
    return (z * np.exp(2j * np.pi * pitch * time)).real


def render(capture_dir, row, filters, gain=None):
    """Return mono 8 kHz PCM and the fixed gain of the receiver render."""
    path = (Path(capture_dir) / row["file"]).resolve()
    native_rate = row["capture_sample_rate"]
    center = row.get("center_hz", row.get("capture_center_hz"))
    target = row.get("rf_hz", round(center + row["offset_hz"], 3))
    recipe = row.get("render_recipe", {}).get("band_stage")
    if recipe:
        recipe = tuple(recipe[k] for k in ("rate_hz", "center_hz", "low_hz", "high_hz", "gain"))
    first, last = (round(row[k] * RATE) for k in ("start_s", "end_s"))
    start = max(0, first - RATE // 6)
    stop = min(last + RATE // 6, len(raw_iq(path)) * RATE // native_rate)
    z = channel_baseband(path, native_rate, center, recipe, target, start, stop)
    x = receiver_filter(z, start, filters["filter_hz"], filters["tone_hz"],
                        filters["filter_center_minus_signal_hz"], filters["method"],
                        filters["shape"])[first - start:last - start]
    if gain is None:
        gain = 29500 / max(float(abs(x).max()), 1e-18)
    pcm = np.rint(np.clip(x * gain, -32768, 32767)).astype("<i2")
    return pcm, gain
