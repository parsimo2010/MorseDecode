"""Blind cross-view recovery study. Validate all proposed keys on the original waveform."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .adjudicate import lookup, open_db
from .consensus import Evidence, examine, samples
from .coverage import compressed, read_line, write_line
from .publish import write
from .read_audit import compare, strata
from .supplement import extend
from .survey import digest


def audit(folder, enhanced):
    maps = {r["id"]: r["view"] for r in read_line(enhanced / "mapping.jsonl.gz")}
    passes = []
    for side in ("a", "b"):
        ledger = enhanced / (side + ".jsonl.gz")
        data = {r["id"]: r for r in read_line(ledger)}
        if set(maps.values()) != data.keys():
            raise ValueError("Missing enhanced readings")
        passes.append(data)
    originals = open_db(folder / "frozen.sqlite3")
    report = defaultdict(lambda: defaultdict(Counter))
    output = enhanced / "comparisons.jsonl.gz"
    with compressed(output) as dst, (folder / "controls.jsonl").open("rb") as file:
        for ref in map(json.loads, file):
            ident = ref["id"]
            duration, a, b = lookup(originals, ident)
            view = maps[ident]
            path = folder / "blind/audio" / (ident + ".wav")
            left, right = (dict(rows[view], id=ident) for rows in passes)
            samples(enhanced / "blind/audio" / (view + ".wav"), view)
            y = Evidence(samples(path, ident))
            obs = {
                pair: examine(x, z, duration, path, signal=lambda: y)
                for pair, x, z in [("ab", a, b), ("av", a, right), ("ub", left, b), ("uv", left, right)]
            }
            extra, reasons = extend(obs)
            rows = {pair: r["agreed"] for pair, r in obs.items()}
            rows.update(extra=extra, combined=obs["ab"]["agreed"] + extra)
            for name, groups in rows.items():
                res = compare([r["keys"] for r in groups], ref["keys"])
                for key in strata(ref):
                    report[name][key].update(res)
            write_line(dst, dict(id=ident, view=view, groups=rows, reasons=reasons))
    originals.close()
    write(
        enhanced / "audit.json",
        dict(
            results=report,
            mapping=digest(enhanced / "mapping.jsonl.gz"),
            ledgers=[digest(enhanced / (side + ".jsonl.gz")) for side in "ab"],
            compared=digest(output),
        ),
    )
    for key, group in report.items():
        data = []
        for name in ("keyed", "weak", "very-weak", "level:-2", "level:1", "negative"):
            s = group[name]
            data.append(str(s["verified"]) + "/" + str(s["accepted"]))
        print(key, *data, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("original", type=Path)
    p.add_argument("enhanced", type=Path)
    args = p.parse_args()
    audit(args.original, args.enhanced)
