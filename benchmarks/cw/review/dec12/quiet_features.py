"""Physical checks for independently located weak marks, with no CWformer or text features."""

import math
from functools import lru_cache

import numpy as np

from .consensus import Evidence, divide, end, matching, samples, start, text
from .corroboration import Witnesses
from .faint_review import integrated
from .pair_reads import verify
from .resolve import ambiguous_boundaries, split_gaps
from .timing_review import tempo


def ratio(num, den):
    return float(10 * np.log10((num + 1e-20) / (den + 1e-20)))


def modulated(base, keys):
    """Test the proposed on-off pattern after removing a steady carrier.

    Derive an oscillator from all down intervals. Check it independently on
    each pulse and its flanking gaps. A fixed tone has zero centered pattern.
    """
    u = float(np.median([k["unit"] for k in keys]))
    centre = float(np.median([k["hz"] for k in keys])) - 700.0
    lo = max(0, round(1000 * (start(keys[0]) - min(0.150, 1.2 * u))))
    hi = min(len(base), round(1000 * (end(keys[-1]) + min(0.150, 1.2 * u))))
    z = base[lo:hi]
    pattern = np.zeros(len(z), dtype=float)
    pieces = []
    for i, key in enumerate(keys):
        for a, b in key["marks"]:
            left, right = round(a * 1000) - lo, round(b * 1000) - lo
            if not (0 <= left < right <= len(z)):
                raise ValueError("Invalid pulse extent")
            trim = min((right - left) // 5, 18)
            pattern[left + trim : right - trim] = 1.0
            pieces.append((left, right, i))
    f = np.arange(len(z)) * (0.001 * 2 * np.pi)
    # Quadratic drift and a phase jump can spread a long carrier over more
    # than one 0.25 Hz bin. Use a modest search around the two measurements.
    nfft = 1 << max(12, (len(z) - 1).bit_length())
    freq = np.fft.fftfreq(nfft, 0.001)
    code = pattern - np.mean(pattern)
    power = abs(np.fft.fft(z * code, nfft)) ** 2
    near = np.flatnonzero((abs(freq - centre) <= 6) & (abs(freq) <= 14))
    best = near[np.argmax(power[near])]
    far = (abs(freq - centre) > 25) & (abs(freq - centre) <= 77)
    rival = (abs(freq - freq[best]) >= max(1.5, 1500 / len(z))) & (abs(freq - centre) <= 20)
    down = power[best]
    detail = dict(
        modulation_snr=ratio(down, np.median(power[far])),
        rival_db=ratio(down, np.max(power[rival])),
        fit_offset=abs(float(freq[best] - centre)),
        duty=float(np.mean(pattern)),
    )
    aligned = z * np.exp(-1j * freq[best] * f)
    detail["steady_ratio"] = ratio(abs(np.dot(aligned, code)) ** 2, abs(aligned.sum()) ** 2)
    readings = [[] for _ in keys]
    # Match one flank of each gap to the length of a dot. Do not borrow
    # samples from the next keyed interval, even when timing is uneven.
    for j, (a, b, index) in enumerate(pieces):
        prior = pieces[j - 1][1] if j else 0
        post = pieces[j + 1][0] if j + 1 < len(pieces) else len(z)
        size = min(b - a, max(5, round(1000 * keys[index]["unit"])))
        left = aligned[max(prior, a - size) : a]
        right = aligned[b : min(post, b + size)]
        trim = min((b - a) // 6, 12)
        pulse = aligned[a + trim : b - trim]
        if not len(pulse) or not len(left) or not len(right):
            raise ValueError("Pulse without an observable boundary")
        signal = pulse.mean()
        edge_left = left.mean()
        edge_right = right.mean()
        change = signal - (edge_left + edge_right) * 0.5
        baseline = 0.5 * (abs(edge_left) ** 2 + abs(edge_right) ** 2)
        mid = len(pulse) // 2
        if not mid:
            raise ValueError("Unresolved pulse")
        p, q = pulse[:mid].mean(), pulse[mid:].mean()
        readings[index].append(
            (
                change,
                ratio(abs(signal) ** 2, baseline),
                float(np.real(p * q.conjugate()) / (1e-18 + abs(p) * abs(q))),
                ratio(abs(signal) ** 2, max(abs(edge_left) ** 2, abs(edge_right) ** 2)),
                ratio(abs(change) ** 2, baseline),
                ratio(abs(signal) ** 2, np.mean(abs(pulse) ** 2)),
            )
        )
    for group in readings:
        values = np.asarray(group)
        delta = values[:, 0]
        state = dict(detail)
        state.update(
            weighted_phase=ratio(abs(delta.mean()) ** 2, np.mean(abs(delta) ** 2)),
            phase_disagreement=float(np.std(np.angle(delta * delta.mean().conjugate()))),
        )
        for k, name in enumerate(("whole", "half_phase", "flank", "change", "pulse_efficiency"), 1):
            state[name + "_min"] = float(values[:, k].real.min())
            state[name + "_mid"] = float(np.median(values[:, k].real))
        yield state


def proposed(a, b, duration, source, pair):
    joint, why, _ = matching(a, b, duration)
    results = []
    for group in divide(joint):
        if len(group) < 2:
            why["isolated"] = why.get("isolated", 0) + len(group)
            continue
        evidence = source()
        stops = set(evidence.interruptions(group)) | set(dict(ambiguous_boundaries(group)))
        stops.update(i for i, k in enumerate(group) if k["votes"] == 1)
        for indices in split_gaps(range(len(group)), stops):
            block = [group[i] for i in indices]
            pattern = "".join(k["pattern"] for k in block)
            if len(block) < 2 or len(pattern) < 5 or len(set(pattern)) < 2:
                problem = "fragment"
            else:
                stats = evidence.stats(block)
                if not stats or stats["pulse_count"] < 5:
                    problem = "short-pulses"
                elif stats["carrier_peak_db"] < 5 or stats["phase_hz"] > 24 or stats["units_mad"] > 0.85:
                    problem = "unclear-carrier-or-clock"
                elif (
                    stats["contrast_db"] < 0.2 or stats["on_fraction"] < 0.32 or stats["troughs"] < 0.21
                ):
                    problem = "weak-modulation"
                else:
                    results.append(
                        dict(
                            keys=block,
                            text=text(block),
                            stats=stats,
                            proposal=len(results),
                            readers=pair,
                            witnesses=[pair] * len(block),
                            decision="supported",
                        )
                    )
                    continue
            why[problem] = why.get(problem, 0) + len(block)
    return results, why


def review(a, b, duration, path, pair="yz"):
    if pair not in ("yz", "jk"):
        raise ValueError("Unregistered pair")
    if a["id"] != b["id"]:
        raise ValueError("Mismatched recordings")
    for row in (a, b):
        verify(row, duration)

    @lru_cache(maxsize=1)
    def source():
        return Evidence(samples(path, a["id"]))

    groups, why = proposed(a, b, duration, source, pair)
    data = Witnesses(dict(left=a, right=b), duration, source)
    measurements = []
    for g in groups:
        keys = g["keys"]
        values = []
        track = modulated(source().base, keys)
        for i, (x, k, q) in enumerate(zip(data.group(g), keys, track, strict=True)):
            x.update(q)
            x.update(tempo(keys, i))
            x.update(integrated(source().base, k))
            for side, row, j in (("left", a, k["a"]), ("right", b, k["b"])):
                c = row["chars"][j]
                x[side + "_confidence"] = float(c["confidence"])
                x[side + "_ratio"] = c["unit"] / k["unit"]
                x[side + "_duration"] = (end(c) - start(c)) / k["unit"]
            if not all(math.isfinite(n) for n in x.values()):
                raise ValueError("Invalid acoustic evidence")
            values.append(x)
        measurements.append(values)
    source.cache_clear()
    return dict(id=a["id"], agreed=groups, measurements=measurements, reasons=why)


def features(values):
    """Attach local context, excluding character identity and the text."""
    for i, v in enumerate(values):
        result = dict(v)
        for direction, j in (("before", i - 1), ("after", i + 1)):
            other = values[j] if 0 <= j < len(values) else None
            for name in (
                "left_confidence",
                "right_confidence",
                "left_ratio",
                "right_ratio",
                "inner_max",
                "min_margin",
                "pulse_spread",
                "troughs",
                "duration_span",
                "border_min",
                "mark_fading",
                "integrated_low",
                "consistency",
                "coherent",
                "tone",
                "pre_key",
                "post_key",
                "local_margin",
                "gap_margin",
                "separation",
                "weighted_phase",
                "change_min",
                "half_phase_min",
                "flank_mid",
                "whole_mid",
            ):
                result[direction + "_" + name] = other[name] if other else 0.0
        yield result
