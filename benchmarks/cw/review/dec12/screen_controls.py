"""Test the alternating carrier screen against the original I/Q control audio."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .consensus import samples
from .coverage import read_line
from .extract import guide
from .publish import write
from .screen import alternate
from .survey import AUDIO, digest


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("comparisons", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    controls = args.folder / "controls.jsonl"
    with controls.open("rb") as src:
        labels = {r["id"]: ("keyed" if r["keys"] else r["type"]) for r in map(json.loads, src)}
    data = defaultdict(lambda: defaultdict(Counter))
    for r in read_line(args.comparisons):
        kind = labels.pop(r["id"])
        if not r["groups"]["combined"]:
            continue
        y = samples(args.folder / "blind/audio" / (r["id"] + ".wav"), r["id"]) * 32768
        for category in ("ab", "extra"):
            for group in r["groups"][category]:
                k = group["keys"]
                a = max(0, round((k[0]["marks"][0][0] - 0.07) * AUDIO))
                b = min(len(y), round((k[-1]["marks"][-1][1] + 0.07) * AUDIO))
                g = guide(dict(keys=k, bounds=(a, b)))
                result = alternate(y[a:b], g["pitch"], g["edges"])
                row = data[category][kind]
                row.update(groups=1, symbols=len(k))
                if result:
                    row["possible"] += 1
                    if result["flag"]:
                        row.update(flagged=1, flagged_symbols=len(k))
    if labels:
        raise ValueError("Missing comparisons")
    report = dict(comparisons=digest(args.comparisons), controls=digest(controls), results=data)
    write(args.out, report)
    print(dict(data))


if __name__ == "__main__":
    main()
