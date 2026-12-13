"""Test pulse support by coherently integrating longer signals on a measured carrier."""

from functools import lru_cache

import numpy as np
from scipy.ndimage import gaussian_filter1d

from .consensus import Evidence, end, samples, start
from .corroboration import Witnesses
from .faint_review import integrated
from .pair_reads import verify
from .quiet_features import modulated, proposed, ratio
from .timing_review import tempo


class SlowEvidence(Evidence):
    """Use a fraction of a measured dit, reaching a longer aperture on slow senders."""

    def envelope(self, hz, unit):
        sigma = int(np.clip(round(135 * unit), 2, 39))
        shift = round(hz - 700)
        key = (sigma, shift)
        if key not in self.envelopes:
            x = self.base * np.exp(-2j * np.pi * shift * self.clock).astype("F")
            self.envelopes[key] = gaussian_filter1d(x, sigma)
        return self.envelopes[key]


def margins(base, group):
    """Compare a mark to adjacent gaps and alternative shifted pulse fits.

    Measure two disjoint halves so that a single peak in noise cannot support both.
    A frequency and pulse timing come from the two existing readings. Nothing
    here is free to move the mark or change an agreed pattern.
    """
    pulses = [(i, round(a * 1000), round(b * 1000)) for i, k in enumerate(group) for a, b in k["marks"]]
    values = [[] for _ in group]
    for j, (i, a, b) in enumerate(pulses):
        k = group[i]
        u = round(1000 * k["unit"])
        left = max(a - u, pulses[j - 1][2] if j else 0)
        right = min(b + u, pulses[j + 1][1] if j + 1 < len(pulses) else len(base))
        if not 0 <= left < a < b < right <= len(base) or b - a < 3:
            raise ValueError("Missing pulse boundaries")
        t = np.arange(right - left) / 1000
        x = base[left:right] * np.exp(-2j * np.pi * (k["hz"] - 700) * t)
        lo, hi = a - left, b - left
        n = hi - lo
        width = min(lo, len(x) - hi, max(1, min(u, n) // 2))
        before = np.mean(x[lo - width : lo])
        after = np.mean(x[hi : hi + width])
        floor = 0.5 * (abs(before) ** 2 + abs(after) ** 2)
        edge = (before + after) * 0.5
        z = x - edge
        mid = (lo + hi) // 2
        first, second = z[lo:mid].mean(), z[mid:hi].mean()
        score = abs(z[lo:hi].mean()) ** 2
        alternatives = [abs(z[lo + d : hi + d].mean()) ** 2 for d in (-width, width)]
        phase = (first * second.conjugate()).real / (1e-18 + abs(first) * abs(second))
        values[i].append(
            (
                ratio(score, max(alternatives)),
                ratio(min(abs(first) ** 2, abs(second) ** 2), floor),
                float(phase),
                ratio(min(abs(first) ** 2, abs(second) ** 2), max(abs(first) ** 2, abs(second) ** 2)),
                ratio(abs(x[lo:hi].mean()) ** 2, np.mean(abs(x[lo:hi]) ** 2)),
                ratio(score, abs(before - after) ** 2),
            )
        )
    for group_values in values:
        a = np.asarray(group_values)
        row = {}
        for i, name in enumerate(("alignment", "both", "phase", "balance", "focus", "surround")):
            row["support_" + name + "_min"] = float(a[:, i].min())
            row["support_" + name + "_median"] = float(np.median(a[:, i]))
        yield row


def review(a, b, duration, path):
    if a["id"] != b["id"]:
        raise ValueError("Different anonymous waveforms")
    for row in a, b:
        verify(row, duration)

    @lru_cache(maxsize=1)
    def source():
        return SlowEvidence(samples(path, a["id"]))

    groups, why = proposed(a, b, duration, source, "mn")
    data = Witnesses(dict(left=a, right=b), duration, source)
    measurements = []
    for g in groups:
        keys = g["keys"]
        values = []
        wave = source().base
        tracks = zip(data.group(g), keys, modulated(wave, keys), margins(wave, keys), strict=True)
        for i, (x, k, q, v) in enumerate(tracks):
            x.update(q)
            x.update(v)
            x.update(tempo(keys, i))
            x.update(integrated(wave, k))
            for side, row, j in (("left", a, k["a"]), ("right", b, k["b"])):
                c = row["chars"][j]
                x[side + "_confidence"] = float(c["confidence"])
                x[side + "_ratio"] = c["unit"] / k["unit"]
                x[side + "_duration"] = (end(c) - start(c)) / k["unit"]
            if not np.isfinite(list(x.values())).all():
                raise ValueError("Invalid evidence")
            values.append(x)
        measurements.append(values)
    source.cache_clear()
    return dict(id=a["id"], agreed=groups, measurements=measurements, reasons=why)
