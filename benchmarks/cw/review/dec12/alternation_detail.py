"""Check occupancy and change synchrony at the short-aperture alternation candidates."""

import argparse
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d

from .alternation_context import envelope
from .consensus import samples
from .coverage import read_line
from .publish import write
from .resolve import HDSDR, folder, load_json
from .survey import ROOT, digest


def occupancy(x, y):
    """Independent testing at both oscillators after local gain adjustment."""
    ref = np.stack([x, y], axis=-1).astype("f")
    high = np.percentile(ref, 90, axis=0)
    power = ref / np.maximum(high, 1e-9)
    # If the adjacent carrier has been switched on, the other should be
    # quiet. Lower the envelope threshold to include slow fades.
    live = power > 0.42
    silent = power < 0.22
    both = live.all(axis=1)
    neither = silent.all(axis=1)
    only = ((live[:, 0] & silent[:, 1]) | (live[:, 1] & silent[:, 0])).mean()
    return dict(
        milliseconds=len(x),
        simultaneous=round(float(both.mean()), 4),
        neither=round(float(neither.mean()), 4),
        exclusive=round(float(only), 4),
    )


def edges(x, y, shift):
    """At a clear rise or fall in either carrier, test the other at the same instant."""
    scales = np.percentile(np.stack((x, y)), 90, axis=1)
    u, v = (wave / max(scale, 1e-9) for wave, scale in zip([x, y], scales))
    delta = max(4, round(1100 / abs(shift)))
    # Short smoothing limits single-sample fluctuations. Mark maxima every
    # few ms, requiring a measurable change on the target oscillator.
    u, v = (uniform_filter1d(z, max(2, delta // 2)) for z in (u, v))
    step = max(1, delta // 4)
    a = (u[delta:] - u[:-delta])[::step]
    b = (v[delta:] - v[:-delta])[::step]
    key = abs(a) > 0.44
    opposed = key & (a * b < 0.0) & (abs(b) > 0.26)
    return dict(
        sampled_changes=int(key.sum()),
        opposite=int(opposed.sum()),
        fraction=round(float(opposed.sum() / max(1, key.sum())), 4),
    )


def inspect(wave, f, delta, start, stop):
    a = max(0, start - 16000)
    b = min(len(wave), stop + 16000)
    width = round(8000 / abs(delta))
    x, y = [envelope(wave[a:b], p, width) for p in (f, f + delta)]
    central = slice((start - a) // 8, (stop - a) // 8)
    return dict(
        crop=occupancy(x[central], y[central]),
        vicinity=occupancy(x, y),
        switches=edges(x, y, delta),
    )


def run(work, active, screen, context, previous):
    base = load_json(screen)
    extra = load_json(context)
    if (
        base["script"] != digest(ROOT / "fast_alternation.py")
        or extra["screen"] != digest(screen)
        or extra["script"] != digest(ROOT / "alternation_context.py")
        or extra["results"].keys() != base["results"].keys()
    ):
        raise ValueError("Mismatched checks")
    old = {c["id"] for c in load_json(previous)["clips"]}
    details = []
    for name, part in extra["results"].items():
        source = base["results"][name]
        flags = {m["id"]: m for m in part["observations"] if m["priority"]}
        if not flags:
            continue
        selected = {m["id"]: m for m in source["examples"] if m["id"] in flags}
        prefix = ROOT / "accepted" / name
        lock = Path(str(prefix) + "-lock.json")
        if digest(lock) != source["lock"]:
            raise ValueError("Wrong catalog")
        meta = load_json(lock)
        paths = {k: Path(str(prefix) + "-" + k + ".jsonl.gz") for k in ("evidence", "catalog")}
        if any(digest(f) != meta[k] for k, f in paths.items()):
            raise ValueError("Unexpected reference hash")
        guides = read_line(paths["evidence"])
        for rec in read_line(paths["catalog"]):
            ch = rec["channel"]
            for clip in rec["clips"]:
                row = next(guides)
                key = clip["id"]
                if row["id"] != key:
                    raise ValueError("Incorrect guide")
                if key not in flags:
                    continue
                pack = ch["survey"]
                parent = active if pack in (*HDSDR, "hdsdr-drift") else work
                path = folder(parent, pack) / "blind/audio" / (ch["review_id"] + ".wav")
                audio = samples(path, ch["review_id"])
                values = inspect(
                    audio,
                    row["guide"]["pitch"],
                    selected[key]["delta_hz"],
                    clip["start_frame"],
                    clip["end_frame"],
                )
                details.append(
                    dict(
                        id=key,
                        part=name,
                        withheld=key in old,
                        aperture=selected[key],
                        context=flags.pop(key),
                        **values,
                    )
                )
        if flags or next(guides, None) is not None:
            raise ValueError("Missing flagged intervals")
    return dict(
        script=digest(Path(__file__)),
        screen=digest(screen),
        context=digest(context),
        previous=digest(previous),
        observations=details,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("--active", type=Path, required=True)
    p.add_argument("--screen", type=Path, default=ROOT / "alternation-check.json")
    p.add_argument("--context", type=Path, default=ROOT / "alternation-check-context.json")
    p.add_argument("--previous", type=Path, default=ROOT / "spot13" / "withhold.json")
    p.add_argument("--out", type=Path, default=ROOT / "alternation-detail.json")
    a = p.parse_args()
    data = run(a.work, a.active, a.screen, a.context, a.previous)
    write(a.out, data)
    print("Rechecked", len(data["observations"]))
