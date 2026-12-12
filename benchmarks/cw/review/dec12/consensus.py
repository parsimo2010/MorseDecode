"""Align two frozen anonymous mark transcriptions, then check the physical carrier and gaps."""

import bisect
import hashlib
import math
import statistics
import wave
from collections import Counter

import numpy as np
from scipy import fft, ndimage

from ...measure import CODES

AUDIO = 8000
TONE = 700
SYMBOLS = {pattern: symbol for symbol, pattern in CODES.items()}
ALIASES = {name.strip("<>"): name for name in CODES if name.startswith("<")}
ALIASES.update({"=": "<BT>", "+": "<AR>", "&": "<AS>", "(": "<KN>"})
MEDIAN = statistics.median


def code_ok(c):
    s = c.get("symbol", "").upper()
    if s.startswith("[") and s.endswith("]"):
        s = s[1:-1]
    return CODES.get(ALIASES.get(s, s)) == c["pattern"]


def valid(c, duration):
    marks = c["marks"]
    if not c["ok"] or not marks:
        return "uncertain"
    if not code_ok(c) or len(marks) != len(c["pattern"]):
        return "unsupported-spelling"
    if not (0.009 <= c["unit"] <= 0.55):
        return "unknown-unit"
    if not abs(c["hz"] - TONE) <= 13:
        return "off-target"
    if min(marks[0][0], duration - marks[-1][1]) < 0.009:
        return "partial-edge"
    if any(
        not (0 <= a < b <= duration) or (i and a < marks[i - 1][1]) for i, (a, b) in enumerate(marks)
    ):
        return "unordered-pulses"
    return None


def agreement(a, b):
    if a["pattern"] != b["pattern"]:
        return "different-key"
    if abs(a["hz"] - b["hz"]) > 10:
        return "different-carriers"
    unit = 0.5 * (a["unit"] + b["unit"])
    tol = min(0.043, max(0.010, 0.48 * unit))
    delta = [abs(i - j) for m, n in zip(a["marks"], b["marks"]) for i, j in zip(m, n)]
    if max(delta[0], delta[-1]) > min(0.035, tol) or max(delta) > tol:
        return "different-edges"
    ratio = max(a["unit"], b["unit"]) / min(a["unit"], b["unit"])
    if ratio > 1.85:
        return "different-clocks"
    return max(delta)


def matching(first, second, duration):
    """Monotone one-to-one alignment. A missed or disputed item interrupts both sequences."""
    left, right = first["chars"], second["chars"]
    reason = Counter()
    rejected = []
    valid_b = []
    for j, b in enumerate(right):
        problem = valid(b, duration)
        if not problem:
            valid_b.append((b["marks"][0][0], j))
        else:
            reason["b-" + problem] += 1
    valid_b.sort()
    used = set()
    matched = []
    previous = -1
    for i, a in enumerate(left):
        choices = []
        problem = valid(a, duration)
        if not problem:
            first_edge = a["marks"][0][0]
            st = bisect.bisect_left(valid_b, (first_edge - 0.035, -1))
            problem = "no-second-witness"
            for t in range(st, len(valid_b)):
                b_edge, j = valid_b[t]
                if b_edge > first_edge + 0.035:
                    break
                if j <= previous:
                    continue
                error = agreement(a, right[j])
                if isinstance(error, str):
                    problem = error
                else:
                    choices.append((error, j))
        if not choices:
            reason[problem] += 1
            rejected.append((i, problem))
            continue
        delta, j = min(choices)
        previous = j
        used.add(j)
        b = right[j]
        marks = [[round(0.5 * (p + q), 6) for p, q in zip(m, n)] for m, n in zip(a["marks"], b["marks"])]
        matched.append(
            dict(
                a=i,
                b=j,
                pattern=a["pattern"],
                symbol=SYMBOLS[a["pattern"]],
                marks=marks,
                hz=round(0.5 * (a["hz"] + b["hz"]), 3),
                unit=round(0.5 * (a["unit"] + b["unit"]), 6),
                delta=round(delta, 6),
                votes=int(a["space"]) + int(b["space"]),
            )
        )
    reason["unpaired-second"] += len(valid_b) - len(used)
    return matched, dict(+reason), rejected


def start(c):
    return c["marks"][0][0]


def end(c):
    return c["marks"][-1][1]


def adjacent(c, d):
    return d["a"] == c["a"] + 1 and d["b"] == c["b"] + 1


def divide(keys):
    """Use measured local gap clusters for disputed spacing. Never interpolate a disputed letter."""
    joined = []
    groups = []
    for i, c in enumerate(keys):
        split = None
        c["space"] = False
        c["gap"] = "last"
        if i + 1 < len(keys):
            d = keys[i + 1]
            gap = start(d) - end(c)
            u = 0.5 * (c["unit"] + d["unit"])
            if not adjacent(c, d):
                split = "interrupted"
            elif gap < 0.006:
                split = "overlapping"
            elif gap > max(1.65, 14 * u):
                split = "long-break"
            elif abs(c["hz"] - d["hz"]) > 8.0:
                split = "retuned"
            elif c["votes"] in (0, 2):
                c["space"] = c["votes"] == 2
                c["gap"] = "joint"
            else:
                # Comparable local gaps must have an independent classification from both readers.
                support = {0: [], 2: []}
                for j in range(max(0, i - 10), min(len(keys) - 1, i + 11)):
                    l, r = keys[j], keys[j + 1]
                    if (
                        j != i
                        and l["votes"] in support
                        and adjacent(l, r)
                        and abs(l["hz"] - c["hz"]) <= 5
                        and 0.65 < l["unit"] / u < 1.5
                        and abs(end(l) - end(c)) < 8
                    ):
                        observed = (start(r) - end(l)) / l["unit"]
                        if 1.5 < observed < 14:
                            support[l["votes"]].append(observed)
                letter = MEDIAN(support[0]) if len(support[0]) >= 3 else 3.0
                word = MEDIAN(support[2]) if len(support[2]) >= 2 else max(7.0, letter * 1.9)
                if 2 <= letter <= 5.5 and word >= letter * 1.55 and 1.65 <= gap / u <= letter * 1.19:
                    c["gap"] = "measured-letter"
                elif word >= letter * 1.55 and gap / u >= max(letter * 1.65, word * 0.91):
                    c["gap"] = "measured-word"
                    c["space"] = True
                else:
                    split = "uncertain-spacing"
                c["spacing_evidence"] = [
                    round(gap / u, 3),
                    round(letter, 3),
                    round(word, 3),
                    len(support[0]),
                    len(support[2]),
                ]
        joined.append(c)
        if split or i + 1 == len(keys):
            if split:
                c["gap"] = split
            groups.append(joined)
            joined = []
    return groups


def text(keys):
    return "".join(c["symbol"] + (" " if c["space"] else "") for c in keys).strip()


def samples(path, ident):
    with wave.open(str(path), "rb") as f:
        if (f.getframerate(), f.getsampwidth(), f.getnchannels()) != (AUDIO, 2, 1):
            raise ValueError(path)
        pcm = f.readframes(f.getnframes())
        if hashlib.sha256(b"8000/2/" + pcm).hexdigest() != ident:
            raise ValueError("Audio was modified after assignment")
    return np.frombuffer(pcm, dtype="<i2").astype("f") / 32768


class Evidence:
    """Verify modulation independently of the readers' proposed text using complex samples at 1 kHz."""

    def __init__(self, x):
        # Exact 700 Hz translation. Preserve 100 ms on both sides against circular filtering.
        size = (len(x) + 7999) // 8000 + 1
        spec = fft.rfft(x, n=size * AUDIO)
        bins = np.arange(-500 * size, 500 * size)
        values = spec[bins + TONE * size]
        values[abs(bins) > 280 * size] = 0
        self.base = fft.ifft(fft.ifftshift(values))[: len(x) // 8] * (2 * 1000 / AUDIO)
        self.clock = np.arange(len(self.base)) * 0.001
        self.duration = len(x) / AUDIO
        self.envelopes = {}

    def envelope(self, hz, unit):
        sigma = float(np.clip(round(0.113 * unit * 1000), 2, 11))
        shift = round(hz - TONE)
        key = (sigma, shift)
        if key not in self.envelopes:
            y = self.base * np.exp(-2j * np.pi * shift * self.clock).astype("F")
            self.envelopes[key] = ndimage.gaussian_filter1d(y, sigma)
        return self.envelopes[key]

    def stats(self, keys):
        u = MEDIAN(c["unit"] for c in keys)
        hz = MEDIAN(c["hz"] for c in keys)
        y = self.envelope(hz, u)
        marks = [
            (round(a * 1000), round(b * 1000), m)
            for c in keys
            for (a, b), m in zip(c["marks"], c["pattern"])
        ]
        contours = []
        gaps = []
        pulses = []
        phases = []
        mids = []
        for i, (a, b, m) in enumerate(marks):
            trim = max(1, min(round(0.23 * (b - a)), 24))
            if a + trim >= b - trim:
                return None
            z = y[a + trim : b - trim]
            if not len(z):
                return None
            pulses.append(float(np.mean(abs(z) ** 2)))
            if len(z) >= 5:
                phases.append(float(np.angle(np.vdot(z[:-4], z[4:])) / (0.008 * np.pi)))
            mids.append((a + b) // 2)
            if i:
                previous = marks[i - 1][1]
                gap = a - previous
                if gap <= 2:
                    return None
                part = y[previous + gap // 4 : a - gap // 4]
                gaps.append(float(np.median(abs(part) ** 2)))
                contours.append(float(np.min(abs(part) ** 2)))
        if not gaps:
            return None
        on = np.asarray(pulses)
        down = MEDIAN(pulses)
        up = MEDIAN(gaps)
        contrast = 10 * math.log10((down + 1e-14) / (up + 1e-14))
        fraction = float(np.mean(on > up * 1.4))
        # True dits have key-up valleys. A beating carrier may only modulate the peak level.
        valleys = np.asarray(contours)
        troughs = float(np.mean(valleys < 0.38 * np.minimum(on[1:], on[:-1])))
        residual = MEDIAN(abs(p) for p in phases) if phases else 100.0
        # Compare the carrier with unkeyed receiver bins, including bandwidth-limited noise.
        span = self.base[max(0, marks[0][0] - 60) : min(len(y), marks[-1][1] + 60)]
        n = fft.next_fast_len(len(span))
        spec = abs(fft.fft(span, n=n)) ** 2
        freq = fft.fftfreq(n, 0.001) - (hz - TONE)
        near = abs(freq) <= max(7.0, 1.5 * 1000 / n)
        side = (abs(freq) > 35) & (abs(freq) < 81)
        peak = spec[near].max()
        floor = np.median(spec[side])
        peak_db = 10 * math.log10((1e-16 + peak) / (1e-16 + floor))
        durations = [(b - a) * 0.001 / (3 if m == "-" else 1) for a, b, m in marks]
        return dict(
            down_db=round(10 * math.log10(down + 1e-14), 2),
            contrast_db=round(contrast, 2),
            troughs=round(troughs, 3),
            carrier_peak_db=round(peak_db, 2),
            on_fraction=round(fraction, 3),
            phase_hz=round(residual, 3),
            unit=round(u, 6),
            units_mad=round(MEDIAN(abs(z - u) for z in durations) / u, 3),
            median_ms=round(1000 * MEDIAN(durations), 2),
            pulse_count=len(marks),
            marks="".join(m for _, _, m in marks),
            tone=round(hz, 3),
        )

    def interruptions(self, keys):
        """Split an untranscribed gap when a strong on-frequency pulse was left inside it."""
        lost = []
        for i, (c, d) in enumerate(zip(keys, keys[1:])):
            u = (c["unit"] + d["unit"]) * 0.5
            if start(d) - end(c) < 2.4 * u:
                continue
            y = self.envelope(0.5 * (c["hz"] + d["hz"]), u)
            a, b = round(end(c) * 1000), round(start(d) * 1000)
            margin = max(5, round(u * 380))
            if a + margin >= b - margin:
                continue
            env = abs(y[a + margin : b - margin])
            v, w = c["marks"][-1], d["marks"][0]
            last = float(abs(y[round(sum(v) * 500)]))
            following = float(abs(y[round(sum(w) * 500)]))
            floor = float(np.percentile(env, 18))
            threshold = max(0.55 * (last + following) * 0.5, 3.35 * floor)
            cuts = np.flatnonzero(np.diff((env > threshold).astype("i1"), prepend=0, append=0)).reshape(
                -1, 2
            )
            if any(q - p > max(8, 0.55 * u * 1000) for p, q in cuts):
                lost.append(i)
        return lost


def decision(keys, s):
    """Require nearby keyed modulation. Extra physical evidence for fragments with little context."""
    if not s:
        return "insufficient-pulses"
    count = s["pulse_count"]
    if len(keys) < 2 or count < 4:
        return "short-fragment"
    if s["contrast_db"] < 3.6 or s["on_fraction"] < 0.66 or s["troughs"] < 0.55:
        return "unclear-key-up"
    if s["carrier_peak_db"] < 9.5 or s["phase_hz"] > 9:
        return "unclear-carrier"
    if len(set(s["marks"])) < 2 and len(keys) < 5:
        return "ambiguous-weighting"
    if all(c["symbol"] in "ETISMH" for c in keys) and count < 14:
        return "ambiguous-run"
    if len(keys) <= 3 or count < 9:
        if (
            s["carrier_peak_db"] < 13
            or s["contrast_db"] < 7.0
            or s["troughs"] < 0.7
            or s["phase_hz"] > 6.5
        ):
            return "weak-fragment"
    if s["units_mad"] > 0.52:
        return "unresolved-weighting"
    return "supported"


def examine(a, b, duration, path, *, signal=None):
    if a["id"] != b["id"]:
        raise ValueError("Readers did not receive the same waveform")
    matched, reasons, rejected = matching(a, b, duration)
    excluded, agreed = [], []
    y = None
    for keys in divide(matched):

        def defer(group, reason, stats=None):
            excluded.append(
                dict(
                    a=[group[0]["a"], group[-1]["a"]],
                    b=[group[0]["b"], group[-1]["b"]],
                    decision=reason,
                    stats=stats,
                )
            )

        if len(keys) < 2:
            defer(keys, "isolated")
            continue
        if y is None:
            y = signal() if signal is not None else Evidence(samples(path, a["id"]))
        interruptions = y.interruptions(keys)
        pos = 0
        for i in interruptions + [len(keys) - 1]:
            group = keys[pos : i + 1]
            pos = i + 1
            if i in interruptions:
                group[-1]["gap"] = "possible-intervening-key"
                group[-1]["space"] = False
            stats = y.stats(group)
            verdict = decision(group, stats)
            if verdict != "supported":
                defer(group, verdict, stats)
                continue
            agreed.append(dict(text=text(group), keys=group, stats=stats, decision=verdict))
    return dict(
        id=a["id"],
        attempts=[len(a["chars"]), len(b["chars"])],
        paired=len(matched),
        reasons=reasons,
        unmatched=rejected,
        excluded=excluded,
        agreed=agreed,
    )
