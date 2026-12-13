"""Blind CW search primitives for 48 kHz complex baseband. No text or symbol estimates."""

import hashlib
import math
import struct
import wave
from datetime import datetime, timezone
from functools import lru_cache

import numpy as np
from scipy import fft, ndimage, signal

RATE = 48000
AUDIO = 8000
GRID = 500
TILE = 32
CONTEXT = 4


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
        (
            int(fine[i]),
            round(float(score[i]), 2),
            round(float(max(p[i] for p in strong)), 2),
        )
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


def excess(spectrum, cells):
    # Estimate local noise per independent narrow bin from its surrounding 80 Hz.
    # The exponential median correction avoids treating a neighboring line as background.
    power = np.abs(spectrum) ** 2
    floor = np.median(power.reshape(*power.shape[:-1], -1, cells), axis=-1) / np.log(2)
    floor = np.maximum(floor, np.maximum(1e-18, np.median(floor) * 0.004))
    return (power.reshape(*power.shape[:-1], -1, cells) / floor[..., None]).reshape(power.shape)


def weak_peaks(x, spectrum, n):
    # Full-tile coherent component plus 4 s windows with 50% overlap.
    # A mild taper preserves compact intermittent bursts around a boundary.
    complete = excess(spectrum, 80 * n)
    size = 4 * RATE
    span = len(x)
    tail = ((-span) % (size // 2)) if span >= size else size - span
    data = np.lib.stride_tricks.sliding_window_view(np.pad(x, (0, tail)), size)[:: size // 2]
    window = signal.windows.tukey(size, 0.25).astype("f")
    short = np.zeros(size, dtype="f")
    for frames in np.array_split(data, (len(data) + 3) // 4):
        short = np.maximum(short, excess(fft.fft(frames * window), 320).max(0))
    proposals = []
    for scores, grid, threshold in ((complete, n, 19.0), (short, 4, 16.5)):
        # Circular extension to include zero frequency as a candidate.
        ix = (
            signal.find_peaks(
                np.r_[scores[-1:], scores, scores[:1]],
                height=threshold,
                distance=grid * 8,
            )[0]
            - 1
        )
        for p in ix:
            if 0 <= p < len(scores):
                hz = (p if p < len(scores) // 2 else p - len(scores)) / grid
                proposals.append((int(round(hz * n)), round(float(scores[p]), 2), grid))
    accepted = []
    for k, score, grid in sorted(proposals, key=lambda z: -z[1]):
        if all(abs(k - a[0]) > 8 * n for a in accepted):
            accepted.append([k, score, grid])
    return accepted


def time_frequency(x, resolution):
    """Independent short-time spectra at two grid phases. Normalize locally in time and frequency."""
    size = RATE // resolution
    span = len(x)
    count = (span + size - 1) // size
    x = np.pad(x, (0, (count + 1) * size - span))
    window = signal.windows.hann(size, sym=False).astype("f")
    # Use local spatial and temporal medians so strong impulsive static raises its own noise estimate.
    series = []
    for shift in [0, size // 2]:
        spectrum = fft.fft(x[shift : shift + count * size].reshape(count, size) * window)
        power = abs(spectrum) ** 2
        width = 240 // resolution
        group = power.reshape(count, -1, width)
        floor = np.median(group, axis=2) / np.log(2.0)
        frequency = ndimage.median_filter(floor, (1, 3), mode="wrap")
        temporal = ndimage.median_filter(floor, (min(9, count), 1), mode="nearest")
        level = np.maximum(np.sqrt(frequency * temporal), np.median(floor) * 0.003 + 1e-20)
        # A time-local increase over the whole passband is consistent with an impulse.
        inflation = np.median(floor, axis=1) / max(np.median(floor), 1e-20)
        level *= np.maximum(1, np.sqrt(inflation))[:, None]
        values = (group / level[..., None]).reshape(power.shape).astype("f")
        series.append(values)
    return np.maximum(*series)


def intermittent(x):
    """No dot length, speed, duty cycle, element shape, or minimum character count is required."""
    events = []
    for hz in (2, 16):
        p = time_frequency(x, hz)
        # One burst, a short run of multiple changes, and a slower persistent track.
        candidates = [(p.max(0), 21 if hz == 16 else 16)]
        for seconds in (2, 8):
            count = seconds * hz
            if len(p) < count:
                continue
            # Several possible carrier slopes through the time-frequency plane.
            best = np.zeros(p.shape[1], dtype="f")
            width = count if hz == 2 else count // 2
            for slope in [-1, 0, 1] if hz == 2 else [0]:
                for start in range(0, len(p) - width + 1, max(1, width // 2)):
                    part = p[start : start + width]
                    if slope:
                        part = np.stack(
                            [
                                np.roll(y, round(slope * (i - width / 2) / (hz * hz)))
                                for i, y in enumerate(part)
                            ]
                        )
                    best = np.maximum(best, part.mean(0))
            # The null mean after taking two offset time frames is approximately 1.5.
            candidates.append((best, 1.77 + 7.4 / np.sqrt(width) + 9 / width))
        relative = np.maximum.reduce([values / th for values, th in candidates])
        where = (
            signal.find_peaks(
                np.r_[relative[-1:], relative, relative[:1]],
                height=1.0,
                distance=max(1, 10 // hz),
            )[0]
            - 1
        )
        for i in where:
            if 0 <= i < len(relative):
                freq = int((i if i < len(relative) // 2 else i - len(relative)) * hz)
                events.append((freq, round(float(relative[i]), 4), hz))
    return sorted(events, key=lambda r: -r[1])


def proposals(x, n, primary, deep):
    # Retain all earlier first-pass spectral peaks that did not pass a keying test.
    # A frequency is already covered only if it is close to an actual review center.
    known = [c["k"] for doc in [primary, deep] for c in doc["channels"]]
    old = [(k, score, 0) for _, score, _, k, _ in primary["peaks"]]
    events = intermittent(x)
    fresh = [(freq * n, score, hz) for freq, score, hz in events]
    chosen = []
    grid = np.zeros(RATE, dtype=bool)

    def cover(k):
        center = round(k / n)
        grid[(np.arange(-8, 9) + center) % RATE] = True

    for k in known:
        cover(k)
    for k, score, hz in old + fresh:
        if not grid[round(k / n) % RATE]:
            chosen.append([int(k), score, hz])
            cover(k)
    return events, chosen


def burst_scores(x):
    """Integrate across ~1 Hz of drift with no requirement that keying be periodic."""
    # A one-second Tukey FFT at half-second steps. Do not discard partial events at the edges.
    padded = np.pad(x, (RATE // 2, (-len(x)) % (RATE // 2) + RATE // 2))
    data = np.lib.stride_tricks.sliding_window_view(padded, RATE)[:: RATE // 2]
    win = signal.windows.tukey(RATE, 0.25).astype("f")
    raw = abs(fft.fft(data * win)) ** 2
    # For an exponential noise floor mean of lower three quartiles is 0.5379 * E[X].
    # A second, slightly wider estimate is less influenced by individual occupied bins.
    cells = raw.reshape(len(raw), -1, 120)
    local = np.partition(cells, 90, axis=2)[:, :, :90].mean(2) / 0.537902
    wide = ndimage.median_filter(local, (3, 3), mode="wrap")
    floor = np.maximum(0.62 * local + 0.38 * wide, np.median(local) * 0.003 + 1e-19)
    power = (cells / floor[..., None]).reshape(raw.shape)
    # Temper a lone large transient since those have already been covered.
    single = np.minimum(power, 19)
    side = np.roll(single, 1, axis=1) + np.roll(single, -1, axis=1)
    joint = single + 0.60 * side
    best = np.zeros(RATE, dtype="f")
    for count, threshold, values in [
        (8, 35, single),
        (10, 60, joint),
        (6, 46, joint),
        (16, 51, single),
    ]:
        if count > len(raw):
            continue
        csum = np.cumsum(values, axis=0)
        peak = csum[count - 1].copy()
        if len(csum) > count:
            np.maximum(peak, (csum[count:] - csum[:-count]).max(0), out=peak)
        np.maximum(best, peak / threshold, out=best)
    return best


def bursts(x, threshold=0.9):
    power = burst_scores(x)
    idx = signal.find_peaks(np.r_[power[-9:], power, power[:9]], height=threshold, distance=9)[0] - 9
    idx = idx[(0 <= idx) & (idx < RATE)]
    return [
        (int(i) if i < RATE // 2 else int(i - RATE), round(float(power[i]), 5))
        for i in idx[np.argsort(-power[idx])]
    ]


def incremental(events, known, n, threshold=1.0):
    covered = np.zeros(RATE, dtype=bool)
    around = np.arange(-8, 9)
    for k in known:
        covered[(round(k / n) + around) % RATE] = True
    result = []
    for hz, score in events:
        if score >= threshold and not covered[hz]:
            result.append([hz * n, score])
            covered[(hz + around) % RATE] = True
    return result


def slope_spectrum(x):
    """Bank of coherent demodulators for chirping, interrupted carriers."""
    size = RATE * 4
    n = len(x)
    if n < RATE:
        return np.zeros(size, dtype="f")
    pad = (size - n) if n < size else (-n) % (size // 2)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, (0, pad)), size)[:: size // 2]
    t = np.arange(-size // 2, size // 2) / RATE
    angle = (np.pi * t * t).astype("f")
    w = signal.windows.tukey(size, 0.25).astype("f")
    best = np.zeros(size, dtype="f")
    for slope in [0, -0.3, 0.3, -0.6, 0.6, -0.9, 0.9]:
        taper = w * np.exp(-1j * slope * angle)
        for block in np.array_split(frames, (len(frames) + 6) // 7):
            raw = abs(fft.fft(block * taper)) ** 2
            cells = raw.reshape(len(block), -1, 256)
            floor = np.partition(cells, 192, axis=2)[:, :, :192].mean(2) / 0.537902
            # Keep the floor at passband edges from collapsing.
            floor = np.maximum(floor, np.maximum(floor.mean(1, keepdims=True) * 0.0001, 1e-20))
            u = (cells / floor[:, :, None]).reshape(raw.shape)
            value = u + 0.50 * (np.roll(u, 1, axis=-1) + np.roll(u, -1, axis=-1))
            np.maximum(value.max(0), best, out=best)
    return best


def new_sweeps(scores, threshold, known, n):
    p = (
        signal.find_peaks(np.r_[scores[-36:], scores, scores[:36]], height=threshold, distance=36)[0]
        - 36
    )
    p = p[(p >= 0) & (p < len(scores))]
    blocked = np.zeros(len(scores), dtype=bool)
    margin = np.arange(-35, 36)
    for c in known:
        blocked[(round(c * 4 / n) + margin) % len(scores)] = True
    picks = []
    for i in p[np.argsort(-scores[p])]:
        if blocked[i]:
            continue
        k = round(int(i if i < len(scores) // 2 else i - len(scores)) * n / 4)
        picks.append([int(k), round(float(scores[i]), 5)])
        blocked[(i + margin) % len(scores)] = True
    return picks
