"""Independent coincident mark groups in ten blind readings.

Reader positions are recorded for audit. Only continuous signal measurements,
reader confidence and agreement may reach the acoustic veto.
"""

import math
from bisect import bisect_left, bisect_right
from collections import Counter
from functools import lru_cache
from statistics import median

from .consensus import SYMBOLS, Evidence, agreement, end, samples, start, text, valid
from .corroboration import pulse_features
from .faint_review import integrated
from .pair_reads import verify
from .quiet_features import modulated
from .resolve import ambiguous_boundaries, split_gaps
from .timing_review import tempo

# Do not count the underlying fixed-frequency M and N reads in addition to R and S.
READERS = "ghopjkyzrs"


def candidates(passes, duration):
    """Keep reliable intervals and identifiable lower-confidence alternatives."""
    observed = []
    for side, row in zip(READERS, passes, strict=True):
        verify(row, duration)
        for j, c in enumerate(row["chars"]):
            if not (
                c.get("marks")
                and c.get("pattern") in SYMBOLS
                and c.get("hz")
                and c.get("unit")
                and 0 <= c["confidence"] <= 1
            ):
                continue
            if valid(c if c["ok"] else dict(c, ok=True), duration):
                continue
            if any(
                b - a < 0.005 or (i and a - c["marks"][i - 1][1] < 0.004)
                for i, (a, b) in enumerate(c["marks"])
            ):
                continue
            observed.append((start(c), side, j, c))
    observed.sort()
    return observed


def close(a, b):
    return not isinstance(agreement(a, b), str)


def merge(agreed):
    """Coordinate medians preserve absolute time and do not invent any pulse."""
    cs = [v[3] for v in agreed]
    a, b = [v for v in agreed if v[3]["ok"]][:2]
    marks = [
        [round(median(term), 6) for term in zip(*group, strict=True)]
        for group in zip(*(c["marks"] for c in cs), strict=True)
    ]
    delta = max(max(abs(x - y) for m, n in zip(marks, c["marks"]) for x, y in zip(m, n)) for c in cs)
    pattern = cs[0]["pattern"]
    return dict(
        a=a[2],
        b=b[2],
        pair=a[1] + b[1],
        positions={side: index for _, side, index, _ in agreed},
        certain="".join(side for _, side, _, c in agreed if c["ok"]),
        pattern=pattern,
        symbol=SYMBOLS[pattern],
        hz=round(median(c["hz"] for c in cs), 4),
        unit=round(median(c["unit"] for c in cs), 6),
        delta=round(delta, 6),
        marks=marks,
        votes=0,
        space=False,
        gap="last",
    )


def match(passes, duration, reasons):
    seq = candidates(passes, duration)
    times = [v[0] for v in seq]
    # A veto needs all overlapping credible alternatives, including long slow dashes.
    max_length = max((end(x[3]) - x[0] for x in seq if x[3]["ok"]), default=0)
    result = []
    until = -1
    for first, side, index, c in seq:
        if not c["ok"] or first < until:
            continue
        options = seq[bisect_left(times, first - 0.035) : bisect_right(times, first + 0.035)]
        same = [v for v in options if v[1] != side and close(c, v[3])]
        if len(same) < 2:
            reasons["few"] += 1
            continue
        chosen = [(first, side, index, c)]
        taken = {side}
        for v in sorted(same, key=lambda v: (-int(v[3]["ok"]), -v[3]["confidence"], v[1])):
            if v[1] not in taken and all(close(v[3], o[3]) for o in chosen):
                chosen.append(v)
                taken.add(v[1])
        if len(chosen) < 3 or sum(bool(v[3]["ok"]) for v in chosen) < 2:
            reasons["uncertain"] += 1
            continue
        k = merge(sorted(chosen, key=lambda v: (-int(v[3]["ok"]), v[1])))
        if start(k) < until:
            continue
        # Reject confident rival decodings intersecting any part of this key.
        subset = seq[bisect_left(times, start(k) - max_length) : bisect_left(times, end(k))]
        if any(
            a["ok"]
            and abs(a["hz"] - k["hz"]) <= 10
            and min(end(a), end(k)) - max(t, start(k)) > min(0.012, k["unit"] * 0.45)
            and (k["positions"].get(r) != j or not close(k, a))
            for t, r, j, a in subset
        ):
            reasons["conflict"] += 1
            continue
        result.append(k)
        until = end(k) + 0.004
    return result


def intervening(a, b, passes):
    unit = 0.5 * (a["unit"] + b["unit"])
    if not (0.006 <= start(b) - end(a) < 4.6 * unit) or abs(a["hz"] - b["hz"]) > 7:
        return "pause"
    if max(a["unit"], b["unit"]) > 1.68 * min(a["unit"], b["unit"]):
        return "clock"
    linked = []
    for side, row in zip(READERS, passes, strict=True):
        if side not in a["certain"] or side not in b["certain"]:
            continue
        j = a["positions"][side]
        if b["positions"][side] != j + 1 or row["chars"][j]["space"]:
            return "different-gap"
        linked.append(side)
    if len(linked) < 2:
        return "unsupported-gap"
    a["links"] = "".join(linked)
    a["gap"] = "joint"
    return None


def shape(keys):
    code = "".join(k["pattern"] for k in keys)
    return len(keys) >= 2 and len(code) >= 5 and len(set(code)) == 2


def measure(keys, stats, signal, passes):
    result = []
    modulation = modulated(signal.base, keys)
    for i, (k, m) in enumerate(zip(keys, modulation, strict=True)):
        row = {}
        selected = []
        for side, reading in zip(READERS, passes, strict=True):
            j = k["positions"].get(side)
            vote = reading["chars"][j] if j is not None else None
            row[side + "_confidence"] = vote["confidence"] if vote else -1
            row[side + "_credible"] = int(bool(vote and vote["ok"]))
            if vote:
                selected.append(vote)
        conf = sorted([c["confidence"] for c in selected], reverse=True)
        widths = [end(c) - start(c) for c in selected]
        ratios = [c["unit"] / k["unit"] for c in selected]
        align = [
            max(abs(x - y) for a, b in zip(c["marks"], k["marks"]) for x, y in zip(a, b))
            for c in selected
        ]
        row.update(
            credible=len(k["certain"]),
            proposals=len(selected),
            gap_copies=len(k.get("links", "")),
            unit=k["unit"],
            relative_width=(end(k) - start(k)) / k["unit"],
            clock_spread=max(ratios) - min(ratios),
            duration_spread=(max(widths) - min(widths)) / k["unit"],
            min_confidence=conf[-1],
            third_confidence=conf[2],
            median_confidence=median(conf),
            top_confidence=conf[0],
            absolute_delta=max(align),
            typical_delta=median(align) / k["unit"],
            worst_delta=max(align) / k["unit"],
            hz_spread=max(c["hz"] for c in selected) - min(c["hz"] for c in selected),
            preceding=(start(k) - end(keys[i - 1])) / k["unit"] if i else -1,
            following=(start(keys[i + 1]) - end(k)) / k["unit"] if i + 1 < len(keys) else -1,
            neighbors=min(len(q["certain"]) for q in keys[max(0, i - 1) : i + 2]),
        )
        for key in ("contrast_db", "carrier_peak_db", "units_mad", "phase_hz", "troughs", "on_fraction"):
            row[key] = stats[key]
        row.update(m)
        row.update(tempo(keys, i))
        row.update(integrated(signal.base, k))
        row.update(pulse_features(signal.envelope(k["hz"], k["unit"]), k))
        if not all(math.isfinite(x) for x in row.values()):
            raise ValueError("Non-finite evidence")
        result.append(row)
    return result


def assess(job):
    path, duration, passes = job
    if len({r["id"] for r in passes}) != 1 or passes[0]["id"] != path.stem:
        raise ValueError("Unmatched independent observations")
    reasons = Counter()
    keys = match(passes, duration, reasons)

    @lru_cache(maxsize=1)
    def source():
        return Evidence(samples(path, path.stem))

    breaks = set()
    for i, (a, b) in enumerate(zip(keys, keys[1:])):
        reason = intervening(a, b, passes)
        if reason:
            reasons[reason] += 1
            breaks.add(i)
    groups, values = [], []
    for run in split_gaps(range(len(keys)), breaks):
        seq = [keys[j] for j in run]
        if not shape(seq):
            reasons["fragment"] += len(seq)
            continue
        marks = source()
        stops = set(marks.interruptions(seq)) | set(dict(ambiguous_boundaries(seq)))
        for indices in split_gaps(range(len(seq)), stops):
            block = [seq[j] for j in indices]
            if not shape(block):
                reasons["interrupted"] += len(block)
                continue
            stats = marks.stats(block)
            if (
                not stats
                or stats["carrier_peak_db"] < 4
                or stats["phase_hz"] > 25
                or stats["units_mad"] > 0.78
            ):
                reasons["no-physical-match"] += len(block)
                continue
            f = measure(block, stats, marks, passes)
            groups.append(
                dict(
                    keys=block,
                    text=text(block),
                    stats=stats,
                    proposal=len(groups),
                    readers=READERS,
                    witnesses=["".join(k["positions"]) for k in block],
                    decision="supported",
                )
            )
            values.append(f)
    source.cache_clear()
    return dict(
        id=path.stem,
        agreed=groups,
        measurements=values,
        attempts=[len(r["chars"]) for r in passes],
        reasons=reasons,
    )


def context(rows):
    for i, row in enumerate(rows):
        out = dict(row)
        for key in (
            "credible",
            "proposals",
            "typical_delta",
            "median_confidence",
            "clock_spread",
            "duration_spread",
            "absolute_delta",
            "hz_spread",
            "consistency",
            "integrated_low",
            "third_confidence",
            "modulation_snr",
            "coherent",
            "troughs",
        ):
            out["prior_" + key] = rows[i - 1][key] if i else -1.0
            out["next_" + key] = rows[i + 1][key] if i + 1 < len(rows) else -1.0
        yield out
