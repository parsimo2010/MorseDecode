"""Examine the uncropped receiver around every short-aperture alternation flag."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d

from .consensus import samples
from .coverage import read_line
from .publish import write
from .resolve import HDSDR, folder, load_json
from .survey import digest


def envelope(wave, hz, width):
    # 1 ms hops. Two boxcars, each spanning about one beat period, strongly
    # attenuate the other carrier without washing out 10 ms keying.
    phase = np.exp(2j * np.pi * hz / 8000 * np.arange(len(wave)))
    z = uniform_filter1d(wave * phase, width)
    z = uniform_filter1d(z, width)
    return abs(z[::8])


def inspect(wave, pitch, delta, first, last):
    # Listen through either edge of the crop. Test a neighborhood and
    # the interior separately so a short data burst is not diluted away.
    a = max(0, first - 14400)
    end = min(len(wave), last + 14400)
    i = max(0, (first - a) // 8)
    j = (last - a + 7) // 8
    width = round(8000 / abs(delta))
    x, y = [envelope(wave[a:end], f, width) for f in (pitch, pitch + delta)]

    def corr(u, v):
        return round(float((u @ v) / max(1e-15, np.linalg.norm(u) * np.linalg.norm(v))), 4)

    def change(signal):
        return signal - uniform_filter1d(signal, 181)

    # Synchronous changes counter a slowly fading common envelope.
    u, v = map(change, (x, y))
    stretch = slice(max(0, i - 480), j + 480)
    d = max(2, width // 8)
    return dict(
        interior=corr(u[i:j], v[i:j]),
        vicinity=corr(u[stretch], v[stretch]),
        overall=corr(u, v),
        derivative=corr(x[d:] - x[:-d], y[d:] - y[:-d]),
    )


def run(work, active, source, screening):
    found = {c["id"]: c for c in screening["examples"]}
    if digest(source("lock.json")) != screening["lock"]:
        raise ValueError("Screen refers to different data")
    evidence = read_line(source("evidence.jsonl.gz"))
    result = []
    counts = Counter()
    for r in read_line(source("catalog.jsonl.gz")):
        c = r["channel"]
        audio = None
        for clip in r["clips"]:
            g = next(evidence)
            k = clip["id"]
            if k != g["id"]:
                raise ValueError("Changed guide")
            if k not in found:
                continue
            flag = found.pop(k)
            if audio is None:
                personal = c["survey"] in (*HDSDR, "hdsdr-drift")
                parent = folder(active if personal else work, c["survey"])
                audio = samples(parent / "blind/audio" / (c["review_id"] + ".wav"), c["review_id"])
            stats = inspect(
                audio, g["guide"]["pitch"], flag["delta_hz"], clip["start_frame"], clip["end_frame"]
            )
            # Send material with sustained alternation or compelling short
            # evidence to a separate inspection of the waveform.
            priority = (
                stats["overall"] <= -0.25
                or stats["vicinity"] <= -0.38
                or stats["derivative"] <= -0.29
                or (
                    stats["interior"] <= -0.55 and flag["contrast_db"] >= 9 and flag["relative_db"] >= -5
                )
            )
            result.append(dict(id=k, priority=priority, **stats))
            counts["priority"] += int(priority)
            counts["checked"] += 1
    if found or next(evidence, None):
        raise ValueError("Incomplete context")
    return dict(counts=counts, observations=result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("screen", type=Path)
    p.add_argument("--active", type=Path, help="Second work directory holding HDSDR material")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    root = Path(__file__).parent / "accepted"
    ACTIVE = a.active or a.work
    check = load_json(a.screen)
    if check["script"] != digest(Path(__file__).with_name("fast_alternation.py")):
        raise ValueError("Changed aperture test")
    results = {}
    for name, part in check["results"].items():
        local = name == "local"

        def source(key, current=name):
            return a.screen.parent / key if current == "local" else root / (current + "-" + key)

        results[name] = run(a.work, a.work if local else ACTIVE, source, part)
        print(name, results[name]["counts"], flush=True)
    write(a.out, dict(results=results, screen=digest(a.screen), script=digest(Path(__file__))))
