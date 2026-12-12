"""Inspect potential two-tone keying across the full pre-crop receiver window."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from .consensus import Evidence, samples
from .coverage import read_line
from .publish import write
from .resolve import folder, load_json
from .survey import digest


def inspect(wave, pitch, offset):
    """Compare synchronous changes away from the proposed transcription."""
    e = Evidence(wave)
    x = abs(e.envelope(pitch, 0.033))
    y = abs(e.envelope(pitch + offset, 0.033))
    # Local changes in the amplitude envelope remove slow fading.
    a = x - gaussian_filter1d(x, 30)
    b = y - gaussian_filter1d(y, 30)
    # A true alternation should repeat over many symbols. Search a few
    # seconds at a time, as either station may stop sending.
    length = min(len(x), 3200)

    def corr(u, v):
        return float((u @ v) / max(1e-14, np.linalg.norm(u) * np.linalg.norm(v)))

    def sections():
        for i in range(0, len(x) - length + 1, 800):
            yield corr(a[i : i + length], b[i : i + length])

    return dict(overall=round(corr(a, b), 4), strongest=round(min(sections()), 4))


def check_field(work, root):
    screen = load_json(root / "screen.json")
    flags = {r["id"]: r for r in screen["flags"]}
    rows = []
    evidence = read_line(root / "evidence.jsonl.gz")
    for r in read_line(root / "catalog.jsonl.gz"):
        c = r["channel"]
        for clip in r["clips"]:
            k = clip["id"]
            g = next(evidence)
            if g["id"] != k:
                raise ValueError(k)
            if k not in flags:
                continue
            path = folder(work, c["survey"]) / "blind/audio" / (c["review_id"] + ".wav")
            wave = samples(path, c["review_id"])
            obs = inspect(wave, g["guide"]["pitch"], flags.pop(k)["delta"])
            rows.append(dict(id=k, **obs))
    if flags:
        raise ValueError("Missing flagged keys")
    return dict(screen=digest(root / "screen.json"), flagged=rows)


def check_controls(work, compared):
    with (work / "controls.jsonl").open("rb") as src:
        lab = {r["id"]: r for r in map(json.loads, src)}
    rows = []
    for r in read_line(compared):
        k = r["id"]
        ref = lab[k]
        if ref["type"] != "fsk":
            continue
        y = samples(work / "blind/audio" / (k + ".wav"), k)
        obs = inspect(y, ref["hz"], 170)
        rows.append(
            dict(
                id=k,
                snr=ref["snr"],
                proposed=sum(len(g["keys"]) for g in r["groups"]["combined"]),
                **obs,
            )
        )
    return dict(comparisons=digest(compared), controls=rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    ap.add_argument("source", type=Path)
    ap.add_argument("--controls", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    report = (check_controls if args.controls else check_field)(args.work, args.source)
    write(args.out, report)
    rows = report.get("flagged", report.get("controls"))
    print(len(rows), sorted((r["strongest"], r["id"][:10]) for r in rows)[:6])
    if args.controls:
        print([(r["snr"], r["proposed"], r["overall"], r["strongest"]) for r in rows if r["proposed"]])


if __name__ == "__main__":
    main()
