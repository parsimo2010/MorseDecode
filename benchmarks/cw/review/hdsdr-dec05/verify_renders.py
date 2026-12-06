"""Reconstruct the scored PCM from the original HDSDR files and check its hashes."""
import argparse
import hashlib
import json
import warnings
from pathlib import Path

import numpy as np
from scipy import fft, signal
from scipy.io import wavfile


def render(iq, recording):
    channel = recording["channel"]
    start = channel["capture_start_frame"]
    frames = recording["frames"]
    pitch = channel["tone_hz"]
    offset = channel["filter_center_minus_signal_hz"]
    width = channel["filter_hz"]
    if "taps" in channel:
        end = channel["capture_end_frame"]
        data = iq[start:end]
        samples = data[:, 0].astype("f") + 1j * data[:, 1].astype("f")
        freq = channel["rf_hz"] - channel["capture_center_hz"]
        t = np.arange(len(samples)) / 48000
        mixed = samples * np.exp(-2j * np.pi * (freq + offset) * t)
        base = signal.resample_poly(mixed, 1, 6)
        taps = signal.firwin(channel["taps"], width / 2, fs=8000, window=channel["window"])
        filtered = signal.fftconvolve(base, taps, mode="same")
        carrier = np.exp(2j * np.pi * (pitch + offset) * np.arange(len(base)) / 8000)
        audio = (filtered * carrier).real * channel["pcm_gain"]
    else:
        left = channel["iq_fft_start_frame"]
        right = channel["iq_fft_end_frame"]
        n = channel["iq_fft_length"]
        samples = iq[left:right].astype("f").view(np.complex64).ravel()
        spectrum = fft.fft(samples, n=n)
        length = n // 6
        f = fft.fftfreq(length, 1 / 8000)
        response = 1 / np.sqrt(1 + (abs(f - pitch - offset) / (width / 2)) ** (2 * channel["butterworth_order"]))
        bins = np.r_[0:length // 2, -(length - length // 2):0]
        audio = fft.ifft(spectrum[(channel["receiver_mix_bin"] + bins) % n] * response).real / 6
        first = (start - left) // 6
        audio = audio[first:first + frames] * channel["gain"]
    return np.rint(audio).astype("<i2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, help="Directory containing the two original RF WAVs")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    catalog = json.loads((root / "corpus.json").read_text(encoding="utf8"))
    inputs = {}
    checked = 0
    for r in catalog["recordings"]:
        ch = r.get("channel", {})
        if ch.get("split_group") != "hdsdr-20261205-06":
            continue
        name = ch["capture_file"]
        if name not in inputs:
            path = args.captures / name
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    digest.update(block)
            if digest.hexdigest() != ch["capture_sha256"]:
                raise ValueError(f"Input hash mismatch for {name}")
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", wavfile.WavFileWarning)
                rate, inputs[name] = wavfile.read(path, mmap=True)
            if rate != 48000:
                raise ValueError(f"Unexpected sample rate for {name}")
        pcm = render(inputs[name], r)
        if len(pcm) != r["frames"]:
            raise ValueError(f"Length mismatch for {r['id']}")
        for clip in r["clips"]:
            samples = pcm[clip["start_frame"]:clip["end_frame"]]
            if hashlib.sha256(samples.tobytes()).hexdigest() != clip["pcm_sha256"]:
                raise ValueError(f"PCM mismatch for {clip['id']}")
            checked += 1
    print(f"Verified {checked} clips from {len(inputs)} IQ files")


if __name__ == "__main__":
    main()
