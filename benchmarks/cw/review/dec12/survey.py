"""Full-band I/Q survey, channel rendering and source mapping for the December HDSDR batch."""

import argparse
import hashlib
import json
import math
import os
import struct
import time
import wave
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import fft, ndimage, signal

RATE = 48000
AUDIO = 8000
GRID = 500
TILE = 32
CONTEXT = 4
ROOT = Path(__file__).resolve().parent
REGISTRY = ROOT / "captures.json"


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for part in iter(lambda: stream.read(1 << 20), b""):
            result.update(part)
    return result.hexdigest()


def inspect(path):
    """Use actual payload length. Two unfinished RIFF headers have zero length fields."""
    size = path.stat().st_size
    offset = 216 if path.suffix == ".wav" else 0
    if (size - offset) % 4:
        raise ValueError("Incomplete I/Q sample")
    samples = (size - offset) // 4
    header = {}
    if offset:
        with path.open("rb") as stream:
            raw = stream.read(offset)
        if (
            raw[:4] != b"RIFF"
            or raw[8:16] != b"WAVEfmt "
            or struct.unpack_from("<HHIIHH", raw, 20) != (1, 2, RATE, RATE * 4, 4, 16)
            or raw[36:40] != b"auxi"
            or raw[208:212] != b"data"
        ):
            raise ValueError(path.name)
        riff, length = (struct.unpack_from("<I", raw, i)[0] for i in [4, 212])
        if (riff, length) not in [(size - 8, size - offset), (0, 0)]:
            raise ValueError("Inconsistent file sizes")

        def stamp(i):
            y, mo, _, d, h, m, s, ms = struct.unpack_from("<8H", raw, i)
            return datetime(y, mo, d, h, m, s, ms * 1000, tzinfo=timezone.utc).isoformat()

        utc = stamp(44)
        center = struct.unpack_from("<I", raw, 76)[0]
        header = dict(header_end_utc=stamp(60), zero_length_recovered=length == 0)
    else:
        utc = (
            datetime.strptime(path.name[6:22], "%Y%m%d_%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()
        )
        center = int(path.name.split("_")[3].removesuffix("kHz")) * 1000
    return dict(
        file=path.name,
        sha256=digest(path),
        frames=samples,
        rate=RATE,
        payload_byte=offset,
        center_hz=center,
        start_utc=utc,
        **header,
    )


def register(folder):
    rows = []
    for path in sorted(folder.glob("HDSDR_*")):
        if path.suffix not in (".wav", ".raw"):
            continue
        src = inspect(path)
        end = src["frames"]
        allocation = [[0, end, "train"]]
        if path.name.startswith("HDSDR_20261205_"):
            allocation = [[0, end, "valid"]]
        elif src["sha256"] in (
            "725c407e2a8e8a2aeac0d9b39e495eedae05077191c356bf8cac69e4638795e8",
            "5fead3790d9aa054a4e4298a5147d00f461cb485998aa39af3875ff1c4f3a6e9",
        ):
            boundary = 3 * end // 4
            allocation = [
                [0, boundary - 60 * RATE, "train"],
                [boundary - 60 * RATE, boundary, "guard"],
                [boundary, end, "valid"],
            ]
        rows.append(dict(src, partition=allocation))
    return rows


@lru_cache(maxsize=6)
def raw_data(folder, name, payload):
    return np.memmap(folder / name, dtype="<i2", mode="r", offset=payload).reshape(-1, 2)


def block(folder, src, start, stop):
    x = raw_data(folder, src["file"], src["payload_byte"])
    if not 0 <= start < stop <= len(x) == src["frames"]:
        raise ValueError("Invalid source bounds")
    return np.ascontiguousarray(x[start:stop], dtype="f").view("F").reshape(-1) / 32768


def peaks(x):
    """A 1 Hz long integration, a 4 Hz short burst search, and 16 Hz wide / rapid keying."""
    seconds = max(1, (len(x) + RATE - 1) // RATE)
    padded = np.pad(x, (0, seconds * RATE - len(x)))
    fine = np.arange(-24000, 24000)
    all_scores, strong = [], []
    for hz, maximum, mean in [(1, 12.9, 4.2), (4, 8.1, 3.25), (16, 5.6, 3.0)]:
        size = RATE // hz
        window = signal.windows.hann(size, sym=False).astype("f")
        power = abs(fft.fft(padded.reshape(-1, size) * window)) ** 2
        power = fft.fftshift(power.reshape(seconds, hz, -1).mean(1), axes=-1)
        step = 160 // hz
        rough = power.reshape(seconds, -1, step).mean(-1)
        floor = np.repeat(ndimage.percentile_filter(rough, 36, (1, 7), mode="wrap"), step, axis=1)
        floor = np.maximum(floor, np.maximum(1e-23, np.median(floor) * 0.002))
        peak = 10 * np.log10(1e-15 + (power / floor).max(0))
        avg = 10 * np.log10(1e-15 + power.sum(0) / floor.sum(0))
        xx = fine[::hz]
        all_scores.append(np.interp(fine, xx, np.maximum(peak - maximum, avg - mean)))
        strong.append(np.interp(fine, xx, peak))
    score = np.maximum.reduce(all_scores)
    # Include the wrap point, the DC region and both skirts of the receiver.
    idx = (
        signal.find_peaks(np.r_[score[-20:], score, score[:20]], height=0, prominence=0.9, distance=15)[
            0
        ]
        - 20
    )
    idx = idx[(0 <= idx) & (idx < len(score))]
    return [
        (int(fine[i]), round(float(score[i]), 2), round(float(max(p[i] for p in strong)), 2))
        for i in idx[np.argsort(-score[idx])]
    ]


def fft_block(x):
    # With whole-second zero padding every receiver shares an exact 1/duration grid.
    n = (len(x) + RATE - 1) // RATE + 1
    spectrum = fft.fft(x, n=n * RATE)
    return spectrum, n


def locate(spectrum, n, freq):
    idx = np.arange((freq - 10) * n, (freq + 10) * n + 1)
    power = abs(spectrum[idx % len(spectrum)]) ** 2
    return int(idx[np.argmax(ndimage.gaussian_filter1d(power, 0.85 * n))])


@lru_cache(maxsize=32)
def bins(n, rate):
    return np.rint(fft.fftfreq(n * rate) * n * rate).astype("i")


def baseband(spectrum, n, k, rate):
    return fft.ifft(spectrum[(k + bins(n, rate)) % len(spectrum)]) * (rate / RATE)


def morphology(base):
    """Detect on/off modulation at several resolutions without assuming a dot length or regular clock."""
    y = base[: len(base) // 5 * 5]
    if len(y) < 100:
        return []
    # Noise estimated from flanking subbands, independent of the dit clock.
    n = len(y) // 5
    spec = abs(fft.fft(y)) ** 2 / len(y)
    w = abs(fft.fftfreq(len(y), 1 / GRID))
    psd = max(1e-20, np.median(spec[(w > 56) & (w < 228)]) / math.log(2))
    tests = []
    for sigma, scale in ((2.1, 3.0), (4.6, 2.65), (9.5, 2.5)):
        smooth = ndimage.gaussian_filter1d(y, sigma)
        env = abs(smooth)
        noise = np.sqrt(psd / (2 * np.sqrt(np.pi) * sigma))
        # Local robust percentiles follow deep fading without using the strongest mark in the tile.
        step = min(n, 50)
        m = (len(env) + step - 1) // step
        q = np.pad(env, (0, m * step - len(env)), mode="edge").reshape(m, -1)
        high = ndimage.percentile_filter(q.max(1), 76, min(m, 15))
        low = ndimage.percentile_filter(q.min(1), 28, min(m, 15))
        threshold = np.maximum(np.repeat(0.40 * high + 0.60 * low, step)[: len(env)], scale * noise)
        mask = env > threshold
        cuts = np.flatnonzero(np.diff(mask.astype("i1"), prepend=0, append=0)).reshape(-1, 2)
        a, b = cuts.T
        # A sustained tone with shallow AM is not evidence of code. Require actual key-up.
        d = b - a
        ok = (d >= max(5, round(sigma * 2.1))) & (d <= 600)
        a, b, d = a[ok], b[ok], d[ok]
        if len(a) < 3:
            continue
        size = np.maximum(1, (b - a) // 4)
        start = a + size
        end = b - size
        integrated = np.cumsum(np.r_[0j, smooth])
        coherent = abs((integrated[end] - integrated[start]) / (end - start))
        mean = np.cumsum(np.r_[0.0, env])
        purity = coherent / np.maximum(1e-12, (mean[end] - mean[start]) / (end - start))
        hull = ndimage.minimum_filter1d(env, 13)
        adjacent = np.minimum(hull[np.maximum(0, a - 6)], hull[np.minimum(len(hull) - 1, b + 6)])
        good = (purity > 0.62) & (coherent > 2.55 * noise) & (adjacent < 0.52 * coherent)
        if not good.any():
            continue
        strength = float(20 * np.log10(np.median(coherent[good]) / noise))
        active = np.flatnonzero(good)
        # Allow long Farnsworth gaps, isolated bursts and heavily weighted characters.
        local = sum(np.diff(a[active]) < 950)
        tests.append(
            [
                sigma,
                int(len(a)),
                int(good.sum()),
                round(strength, 2),
                int(local),
                int(a[active[0]]),
                int(b[active[-1]]),
            ]
        )
    return tests


def plausible(tests):
    return any(
        (good >= 5 and near >= 3 and db >= 9.1) or (good >= 3 and near >= 2 and db >= 11.0)
        for _, _, good, db, near, *_ in tests
    )


def render(spectrum, n, k, frames, width=450, pitch=700, order=5):
    """Zero phase review filter, exact bin shift, PCM scaled once for the complete channel."""
    freq = bins(n, AUDIO)
    response = 1 / np.sqrt(1 + (abs(freq) / (n * width / 2)) ** (2 * order))
    bb = spectrum[(k + freq) % len(spectrum)] * response.astype("f")
    audio = fft.ifft(np.roll(bb, n * pitch)).real[:frames] * (AUDIO / RATE)
    peak = float(abs(audio).max())
    gain = 28800 / max(peak, 1e-12)
    return np.rint(audio * gain).clip(-32768, 32767).astype("<i2").tobytes(), gain


def save_wave(path, pcm):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, AUDIO, len(pcm) // 2, "NONE", "not compressed"))
        f.writeframes(pcm)


def survey(job):
    folder, out, src, split, left, right, begin, end = job
    name = f"{src['sha256'][:12]}_{left:010}"
    ledger = out / "tiles" / (name + ".json")
    if ledger.exists():
        doc = json.loads(ledger.read_bytes())
        return name, len(doc["peaks"]), len(doc["channels"])
    x = block(folder, src, begin, end)
    spectrum, n = fft_block(x)
    rows, channels, seen = [], [], []
    for freq, score, peak in peaks(x):
        k = locate(spectrum, n, freq)
        row = [freq, score, peak, k]
        rows.append(row)
        if any(abs(k - p) < 10 * n for p in seen):
            row.append("duplicate")
            continue
        seen.append(k)
        base = baseband(spectrum, n, k, GRID)[: len(x) * GRID // RATE]
        measurements = morphology(base)
        row.append(measurements)
        if not plausible(measurements):
            continue
        pcm, gain = render(spectrum, n, k, len(x) // 6)
        # Same anonymous PCM key convention as the review-cw blind pack.
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        path = out / "blind" / "audio" / (ident + ".wav")
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        save_wave(tmp, pcm)
        tmp.replace(path)
        channels.append(dict(id=ident, k=k, gain=gain, peak=peak, pitch=700, width=450))
    doc = dict(
        file=src["file"],
        sha256=src["sha256"],
        split=split,
        tile=[left, right],
        bounds=[begin, end],
        n=n,
        peaks=rows,
        channels=channels,
    )
    tmp = ledger.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf8")
    tmp.replace(ledger)
    return name, len(rows), len(channels)


def jobs(folder, out, sources):
    for src in sources:
        for lower, upper, split in src["partition"]:
            for left in range(lower, upper, TILE * RATE):
                right = min(upper, left + TILE * RATE)
                begin = max(lower, left - CONTEXT * RATE)
                end = min(upper, right + CONTEXT * RATE)
                yield folder, out, src, split, left, right, begin, end


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--register", action="store_true")
    p.add_argument("--sample", type=int)
    args = p.parse_args()
    if args.register:
        if REGISTRY.exists():
            raise FileExistsError(REGISTRY)
        rows = register(args.input)
        REGISTRY.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf8")
    else:
        rows = json.loads(REGISTRY.read_bytes())
        for r in rows:
            if digest(args.input / r["file"]) != r["sha256"]:
                raise ValueError(r["file"])
    for f in ["tiles", "blind/audio"]:
        (args.out / f).mkdir(parents=True, exist_ok=True)
    work = list(jobs(args.input, args.out, rows))
    if args.sample:
        work = work[:: max(1, len(work) // args.sample)]
    start = time.time()
    count = scanned = 0
    with ProcessPoolExecutor(args.workers) as pool:
        for i, (tile, peaks_seen, trials) in enumerate(pool.map(survey, work)):
            count += trials
            scanned += peaks_seen
            print(
                i + 1,
                len(work),
                tile,
                peaks_seen,
                trials,
                scanned,
                count,
                round(time.time() - start, 2),
                flush=True,
            )


if __name__ == "__main__":
    main()
