"""Search receiver recordings for unscored CW, including weak, uneven, slow and fast keying.

Run from the checkout with python -m benchmarks.cw.find_candidates INPUT... --output DIR.
This is an offline discovery tool. It measures keying and never assigns text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from scipy import fft, ndimage, signal

from morse_decode.wideband import AUDIO_RATE, Capture, sha256, write_audio

BLOCK_SECONDS = 12
GRID = 500  # Complex time samples per second for timing analysis
TONE = 700
WIDTH = 320  # Full receiver bandwidth, before audio modulation
DIT_SECONDS = np.geomspace(0.016, 0.24, 80)
ROOT = Path(__file__).resolve().parent


def catalog_intervals(recordings, capture, capture_hash=None):
    """Mask scored RF/time cells, including earlier extracts from the same source."""
    rows = []
    if capture_hash is None:
        capture_hash = sha256(capture.path)
    for recording in recordings:
        channel = recording.get("channel", {})
        if channel.get("capture_sha256", recording["sha256"]) != capture_hash:
            continue
        origin = channel.get("render_start_capture_seconds", 0)
        for clip in recording["clips"]:
            if "offset_hz" in channel:
                hz = channel["offset_hz"]
            elif "rf_hz" in channel:
                hz = channel["rf_hz"] - channel["capture_center_hz"]
            else:
                hz = clip.get("measurements", {}).get("tone_hz")
            rows.append((origin + clip["start_frame"] / recording["sample_rate"],
                         origin + clip["end_frame"] / recording["sample_rate"],
                         hz))
    return rows


def peaks(samples, capture, limits, peak_limit):
    """Use local spectral density to detect carriers diluted in a full 250 Hz CW filter."""
    rate = capture.sample_rate
    n = round(rate * 0.125)
    frames = len(samples) // n
    taper = signal.windows.hann(n, sym=False).astype("f")
    z = fft.fft(samples[:frames * n].reshape(frames, n) * taper, axis=1)
    power = (z.real**2 + z.imag**2).mean(axis=0)
    order = np.argsort(fft.fftfreq(n))
    power = power[order]
    freqs = fft.fftfreq(n, 1 / rate)[order]
    # The central peak is narrow compared with the 200 Hz median reference.
    reference = ndimage.median_filter(power, size=25, mode="nearest")
    contrast = 10 * np.log10((power + 1e-20) / (reference + 1e-20))
    ix = signal.find_peaks(contrast, height=3.5, distance=5, prominence=2.5)[0]
    ix = ix[(freqs[ix] >= limits[0]) & (freqs[ix] <= limits[1]) & (abs(freqs[ix]) > 70)]
    ix = sorted(ix, key=lambda j: -contrast[j])[:peak_limit]
    for j in ix:
        a, b, c = np.log(power[j - 1:j + 2] + 1e-20)
        shift = 0.5 * (a - c) / (a - 2 * b + c) if a + c < 2 * b else 0
        yield float(freqs[j] + np.clip(shift, -0.5, 0.5) * rate / n), float(contrast[j])


def channelize(spectrum, frequency, duration, grid=GRID):
    """Select a contiguous slice of a block's complex spectrum in one inverse FFT."""
    length = round(duration * grid)
    bins = np.rint(fft.fftfreq(length) * length).astype(int)
    center = round(frequency * duration)
    return fft.ifft(spectrum[(center + bins) % len(spectrum)]) * (length / len(spectrum))


def free_ranges(existing, hz, start, end):
    spans = [(start, end)]
    for left, right, freq in existing:
        if right <= start or left >= end or (freq is not None and abs(hz - freq) > 65):
            continue
        next_spans = []
        for a, b in spans:
            if left > a:
                next_spans.append((a, min(b, left)))
            if right < b:
                next_spans.append((max(a, right), b))
        spans = next_spans
    return [(a, b) for a, b in spans if b - a >= 1.0]


def class_jitter(widths, gaps, dit):
    """Pool fractional deviations from each element class's own median."""
    classes = (widths[widths < 1.8 * dit], widths[widths >= 1.8 * dit], gaps[gaps < 1.85 * dit])
    residuals = [abs(values / np.median(values) - 1) for values in classes if len(values) >= 3]
    support = sum(map(len, residuals))
    jitter = round(float(100 * np.median(np.concatenate(residuals))), 2) if support >= 8 else None
    return dict(element_jitter_proxy_pct=jitter, jitter_support=support, dot_count=len(classes[0]),
                dash_count=len(classes[1]), intra_gap_count=len(classes[2]))


def keying(base, cell_start, free, spec_db, sigma=3.0):
    # A short coherent average exposes OOK at SNRs below the wide audio floor.
    envelope = abs(ndimage.gaussian_filter1d(base, sigma))
    power = abs(ndimage.gaussian_filter1d(base, 0.52))**2
    first = max(0, math.ceil((free[0] - cell_start) * GRID))
    last = min(len(envelope), math.floor((free[1] - cell_start) * GRID))
    envelope = envelope[first:last]
    power = power[first:last]
    if len(envelope) < GRID:
        return
    low, high = np.percentile(envelope, (18, 85))
    if high < 1.9 * low or high <= 0:
        return
    threshold = low + 0.42 * (high - low)
    mask = envelope > threshold
    edges = np.flatnonzero(np.diff(mask.astype("i1"), prepend=0, append=0)).reshape(-1, 2)
    # Drop clipped symbols close to either boundary. Use only complete run groups.
    edges = edges[(edges[:, 0] >= 8) & (edges[:, 1] <= len(envelope) - 8)]
    if not 6 <= len(edges) <= 300:
        return
    widths = np.diff(edges, axis=1)[:, 0] / GRID
    gaps = (edges[1:, 0] - edges[:-1, 1]) / GRID
    ratio = widths[:, None] / DIT_SECONDS
    nearest = np.where(ratio < 1.8, 1.0, 3.0)
    mark_resid = abs(np.log(np.maximum(ratio, 1e-6) / nearest))
    gap_ratio = gaps[:, None] / DIT_SECONDS
    gap_resid = np.maximum(0, np.minimum(abs(np.log(gap_ratio)), abs(np.log(gap_ratio / 3))))
    # Large gaps and Farnsworth spacing do not determine element speed.
    fit = np.minimum(1, mark_resid).mean(axis=0) + 0.45 * np.where(
        gap_ratio > 2.2, 0, np.minimum(1, gap_resid)).mean(axis=0)
    best = np.argmin(fit)
    dit = DIT_SECONDS[best]
    if sigma != 3.0 and dit * GRID < 2.6 * sigma:
        return  # Dits this short cannot be resolved with this averaging kernel.
    dits = nearest[:, best] == 1
    # Require two timing classes and both short and longer gaps. Continuous tones,
    # stable square-wave interference and many FSK pairs fail these checks.
    if min(sum(dits), sum(~dits)) < 2 or sum(gaps > 1.7 * dit) < 2 or sum(gaps < 1.7 * dit) < 2:
        return
    reliable = mark_resid[:, best] < 0.40
    if reliable.mean() < 0.62:
        return
    # Complete characters must be flanked by a gap. Discard any partial edge group.
    dividers = np.flatnonzero(gaps > 1.85 * dit)
    if len(dividers) < 3:
        return
    i, j = dividers[0] + 1, dividers[-1]
    if j - i < 4:
        return
    def interiors(pairs):
        vals = []
        for left, right in pairs:
            pad = min(3, (right - left) // 4)
            if right - left - 2 * pad >= 3:
                vals.append(power[left + pad:right - pad].mean())
        return np.median(vals) if vals else 0

    on = interiors(edges[i:j + 1])
    off = interiors(zip(edges[i:j, 1], edges[i + 1:j + 1, 0]))
    if not on > off > 0:
        return
    # The search estimate uses our coarse edge mask and ~250 Hz equivalent bandwidth.
    # Published measurements are recomputed with verified marks on the final PCM.
    snr = 10 * math.log10(max(0.001, on / off - 1))
    edge_quality = np.mean(reliable) - fit[best]
    jitter = float(np.median(mark_resid[:, best]))
    left = edges[i, 0] - min(round(0.5 * gaps[i - 1] * GRID), round(0.8 * dit * GRID))
    right = edges[j, 1] + min(round(0.5 * gaps[j] * GRID), round(0.8 * dit * GRID))
    return dict(start_s=round(cell_start + (first + left) / GRID, 6),
                end_s=round(cell_start + (first + right) / GRID, 6),
                wpm=round(1.2 / dit, 2), clock_residual=round(jitter, 3),
                snr_proxy_db=round(snr, 2), spectral_contrast_db=round(spec_db, 2),
                quality=round(float(edge_quality), 4), marks=int(j - i + 1),
                **class_jitter(widths[i:j + 1], gaps[i:j], dit))


def weak_keying(base, cell_start, span, db):
    """Cross-check a narrow coherent envelope against a second integration time."""
    earlier = []
    for sigma in (5.5, 8, 11, 15):
        trial = keying(base, cell_start, span, db, sigma)
        if trial is None:
            continue
        for other in earlier:
            shared = min(trial["end_s"], other["end_s"]) - max(trial["start_s"], other["start_s"])
            longest = max(trial["end_s"] - trial["start_s"], other["end_s"] - other["start_s"])
            if (shared >= 0.65 * longest and abs(math.log(trial["wpm"] / other["wpm"])) < 0.20
                    and min(trial["quality"], other["quality"]) >= 0.43):
                best = max((trial, other), key=lambda row: row["quality"])
                return dict(best, search="weak-consensus")
        earlier.append(trial)


def scan(capture, recorded, peak_limit, weak=False):
    capture_hash = sha256(capture.path)
    existing = catalog_intervals(recorded, capture, capture_hash)
    limits = capture.search_range()
    rate = capture.sample_rate
    report = dict(file=capture.path.name, sha256=capture_hash, sample_rate=rate,
                  mode=capture.mode, frames=capture.frames, search_hz=list(limits),
                  peak_limit=peak_limit, weak=weak, masked_excerpts=len(existing),
                  windows=0, peaks=0, candidates=0)
    rows = []
    for frame in range(0, capture.frames, BLOCK_SECONDS * rate):
        end = min(frame + BLOCK_SECONDS * rate, capture.frames)
        duration = (end - frame) / rate
        if duration < 1:
            break
        start = frame / rate
        nearby = [r for r in existing if r[1] > start and r[0] < end / rate]
        samples = capture.read(frame, end)
        spectrum = fft.fft(samples)
        report["windows"] += 1
        for hz, db in peaks(samples, capture, limits, peak_limit):
            report["peaks"] += 1
            spans = free_ranges(nearby, hz, start, end / rate)
            if not spans:
                continue
            base = channelize(spectrum, hz, duration)
            for span in spans:
                candidate = keying(base, start, span, db)
                if weak and db >= 5 and (candidate is None or candidate["quality"] < 0.65):
                    candidate = weak_keying(base, start, span, db) or candidate
                if candidate:
                    rows.append(dict(file=capture.path.name, offset_hz=round(hz, 3), **candidate))
    report["candidates"] = len(rows)
    return report, rows


def open_capture(path):
    if path.name.startswith("HDSDR_") and path.name.endswith("_RF.wav"):
        return Capture.open(path, mode="iq")
    return Capture.open(path)


def render(capture, candidate):
    """Fixed-gain, frame-aligned receiver render with a 320 Hz FIR channel."""
    rate = capture.sample_rate
    first = round(candidate["start_s"] * rate)
    end = round(candidate["end_s"] * rate)
    divisor = math.gcd(AUDIO_RATE, rate)
    up, down = AUDIO_RATE // divisor, rate // divisor
    # Anchor the resampler to the IQ origin and use context for filter transients.
    left = max(0, (first - rate // 10) // down * down)
    right = min(capture.frames, end + rate // 10)
    t = np.arange(left, right) / rate
    z = capture.read(left, right) * np.exp(-2j * np.pi * candidate["offset_hz"] * t)
    base = signal.resample_poly(z, up, down)
    taps = signal.firwin(401, WIDTH / 2, fs=AUDIO_RATE)
    base = signal.fftconvolve(base, taps, mode="same")
    a, b = round(first * up / down), round(end * up / down)
    base = base[a - left * up // down:b - left * up // down]
    carrier = np.exp(2j * np.pi * TONE * np.arange(a, b) / AUDIO_RATE)
    samples = (base * carrier).real
    gain = 0.84 / max(abs(samples))
    return samples * gain, float(gain)


def coincident_copy(capture, row, existing):
    """Flag RF images by comparing simultaneous modulation at previously scored carriers."""
    rate = capture.sample_rate
    first, end = (round(row[k] * rate) for k in ("start_s", "end_s"))
    duration = (end - first) / rate
    overlaps = [(a, b, hz) for a, b, hz in existing if hz is not None and
                min(b, row["end_s"]) - max(a, row["start_s"]) >= 0.5]
    if not overlaps:
        return False
    spectrum = fft.fft(capture.read(first, end))

    def trace(frequency):
        return abs(ndimage.gaussian_filter1d(channelize(spectrum, frequency, duration), 3))

    target = trace(row["offset_hz"])
    for a, b, hz in overlaps:
        left = max(0, round((a - row["start_s"]) * GRID))
        right = min(len(target), round((b - row["start_s"]) * GRID))
        t, control = target[left:right], trace(hz)[left:right]
        if t.std() > 0 and control.std() > 0 and abs(np.corrcoef(t, control)[0, 1]) > 0.70:
            return True
    return False


def review_pack(rows, captures, recorded, output, limit):
    """Round-robin over acoustic regimes, preferring the strongest timing evidence."""
    groups = [
        ("weak-irregular", lambda r: r["snr_proxy_db"] <= 5 and (r["element_jitter_proxy_pct"] or 0) >= 10),
        ("slow", lambda r: r["wpm"] <= 15),
        ("fast", lambda r: r["wpm"] >= 50),
        ("weak", lambda r: r["snr_proxy_db"] <= 5),
        ("irregular", lambda r: (r["element_jitter_proxy_pct"] or 0) >= 10),
    ]
    ranked = sorted(rows, key=lambda r: (-r["quality"], r["file"], r["start_s"], r["offset_hz"]))
    pools = [(name, filter(test, ranked)) for name, test in groups]
    windows = {name: catalog_intervals(recorded, cap) for name, cap in captures.items()}
    selected = []
    tried = set()
    pack = output / "blind"
    pack.mkdir()
    while pools and len(selected) < limit:
        remaining = []
        for name, pool in pools:
            for row in pool:
                key = (row["file"], row["start_s"], row["offset_hz"])
                if key in tried:
                    continue
                tried.add(key)
                if any(r["file"] == row["file"] and abs(r["offset_hz"] - row["offset_hz"]) < 65
                       and abs(r["start_s"] - row["start_s"]) < 60 for r in selected):
                    continue
                capture = captures[row["file"]]
                if coincident_copy(capture, row, windows[row["file"]]):
                    continue
                anon = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:12]
                samples, gain = render(capture, row)
                write_audio(pack / f"{anon}.wav", samples)
                selected.append(dict(row, anon=anon, regime=name, peak_gain=gain))
                remaining.append((name, pool))
                break
            if len(selected) == limit:
                break
        pools = remaining
    (output / "review-map.json").write_text(json.dumps(selected, indent=2) + "\n", encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=ROOT / "corpus.json")
    parser.add_argument("--weak", action="store_true",
                        help="Retry marginal lines with longer coherent averages and a two-clock agreement check")
    parser.add_argument("--peak-limit", type=int, default=32,
                        help="Maximum locally prominent lines per 12 s cell")
    parser.add_argument("--pack-size", type=int, default=0,
                        help="Render up to this many anonymous 700 Hz review WAVs across target regimes")
    args = parser.parse_args()
    if args.peak_limit < 1 or args.pack_size < 0:
        parser.error("Require a positive peak limit and a nonnegative pack size")
    args.output.mkdir(parents=True, exist_ok=True)
    if args.pack_size and (args.output / "blind").exists():
        parser.error("Choose a fresh output directory for a blind pack")
    recorded = json.loads(args.catalog.read_text(encoding="utf8"))["recordings"]
    captures = {}
    candidates = []
    for path in args.inputs:
        capture = open_capture(path)
        if path.name in captures:
            parser.error(f"Input filenames must be unique: {path.name}")
        captures[path.name] = capture
        report, rows = scan(capture, recorded, args.peak_limit, args.weak)
        candidates.extend(rows)
        (args.output / (path.stem + ".coverage.json")).write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf8")
        (args.output / (path.stem + ".jsonl")).write_text(
            "".join(json.dumps(r) + "\n" for r in rows), encoding="utf8")
        print(json.dumps(report), flush=True)
    if args.pack_size:
        review_pack(candidates, captures, recorded, args.output, args.pack_size)


if __name__ == "__main__":
    main()
