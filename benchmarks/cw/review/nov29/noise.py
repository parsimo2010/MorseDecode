"""Measure common broadband modulation in six-second windows of Gqrx CF32 IQ."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy import fft, signal


def inspect(path):
    rate = int(path.name.split("_")[-2])
    iq = np.memmap(path, dtype="<c8", mode="r")
    windows = []
    for fraction in (0.05, 0.30, 0.55, 0.80):
        first = int(len(iq) * fraction)
        x = iq[first:first + rate * 6]
        # Divide each millisecond into transforms. The median power in each
        # frequency slice reduces the influence of individual CW carriers.
        step = round(rate / 1000)
        nfft = min(128, step)
        bins_per_band = nfft // 8
        taper = np.hanning(nfft).astype("float32")
        count = len(x) // step
        blocks = x[:count * step].reshape(count, step)
        bands = []
        for batch in np.array_split(blocks, 60):
            segments = batch[:, :step // nfft * nfft].reshape(len(batch), -1, nfft)
            power = np.abs(fft.fft(segments * taper, axis=-1)) ** 2
            octants = power[:, :, :8 * bins_per_band].reshape(len(batch), -1, 8, bins_per_band)
            bands.append(np.median(octants, axis=(1, 3)))

        levels = 10 * np.log10(np.maximum(np.vstack(bands), 1e-20))
        common = np.median(levels - np.median(levels, axis=0), axis=1)
        correlations = np.corrcoef(levels.T)[np.triu_indices(8, 1)]
        frequencies, spectrum = signal.welch(common, rate / step, nperseg=min(2000, count))
        peaks, _ = signal.find_peaks(spectrum)
        candidates = (i for i in peaks if 1 <= frequencies[i] <= 400)
        strongest = sorted(candidates, key=spectrum.__getitem__, reverse=True)[:4]

        edges = np.flatnonzero(np.diff((x == 0).astype("int8"), prepend=0, append=0))
        zero_lengths = edges[1::2] - edges[::2]
        raw_blocks = x[:len(x) // 256 * 256].view("uint64").reshape(-1, 256)
        repeated = (raw_blocks[1:] == raw_blocks[:-1]).all(axis=1)
        windows.append({
            "start": first / rate,
            "common_swing_db": float(np.ptp(np.percentile(common, [5, 95]))),
            "interband_r": float(np.median(correlations)),
            "peak_hz": [round(float(frequencies[i]), 2) for i in strongest],
            "longest_zero_samples": int(max(zero_lengths, default=0)),
            "exact_repeated_256": int(np.sum(repeated)),
        })
    return {"file": path.name, "seconds": len(iq) / rate, "windows": windows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps([inspect(path) for path in sorted(args.directory.glob("*.raw"))], indent=2))
