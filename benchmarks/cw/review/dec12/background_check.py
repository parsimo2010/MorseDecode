"""Check accepted injected-trial keying against the unmodified source using identical marks."""

import argparse
import json
from collections import Counter
from itertools import groupby
from pathlib import Path

import numpy as np

from .consensus import Evidence, decision, end, start
from .coverage import read_line
from .publish import write
from .survey import AUDIO, RATE, REGISTRY, ROOT, block, digest, fft_block, render


def audit(directory, inputs, judgments, truth=None):
    reg = {row["sha256"]: row for row in json.loads(REGISTRY.read_bytes())}
    cases = []
    groups = Counter()
    checks = Counter()

    def by_source(entry):
        row = entry["expected"]
        return row["source"], row["start"]

    if truth is None:
        trials = sorted(read_line(judgments), key=by_source)
    else:
        with truth.open("rb") as f:
            targets = {r["id"]: r for r in map(json.loads, f)}
        trials = sorted(
            (dict(expected=targets.pop(r["id"]), reading=r) for r in read_line(judgments)),
            key=by_source,
        )
        if targets:
            raise ValueError("Incomplete control ledger")
    for (sha, origin), it in groupby(trials, key=by_source):
        trials_here = [j for j in it if j["reading"]["agreed"]]
        if not trials_here:
            continue
        src = reg[sha]
        if src["partition"][0][2] != "train" or origin + 40 * RATE > src["partition"][0][1]:
            raise ValueError("Expected training source")
        x = block(inputs, src, origin, origin + 40 * RATE)
        spectrum, n = fft_block(x)
        for trial in trials_here:
            r = trial["expected"]
            raw, _ = render(spectrum, n, round(n * r["hz"]), 40 * AUDIO, width=184)
            y = Evidence(np.frombuffer(raw, dtype="<i2").astype("f") / 32768)
            lo, hi = start(r["keys"][0]), end(r["keys"][-1])
            for i, g in enumerate(trial["reading"]["agreed"]):
                keys = g["keys"]
                s = y.stats(keys)
                finding = decision(keys, s)
                interruptions = y.interruptions(keys)
                intact = finding == "supported" and not interruptions
                outside = sum(end(k) < lo or start(k) > hi for k in keys)
                mode = (
                    "clear-background"
                    if intact and outside == len(keys)
                    else "background-present"
                    if intact
                    else "injection-dependent"
                )
                checks[mode] += len(keys)
                groups[mode] += 1
                cases.append(
                    dict(
                        id=r["id"],
                        index=i,
                        snr=r["snr"],
                        style=r["style"],
                        keys=len(keys),
                        outside=outside,
                        finding=finding,
                        interruptions=interruptions,
                        background=s,
                        disposition=mode,
                    )
                )
    result = dict(judgments=digest(judgments), groups=groups, keys=checks, cases=cases)
    if truth:
        result["truth"] = digest(truth)
    write(directory, result)
    print(groups, checks, Counter(case["disposition"] for case in cases if case["snr"] < 0), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("judgments", type=Path)
    ap.add_argument("--input", type=Path, default=Path.home() / "Documents/HDSDR")
    ap.add_argument("--out", type=Path, default=ROOT / "transient-background.json")
    ap.add_argument("--truth", type=Path, help="Separate anonymous truth map for corroborated controls")
    args = ap.parse_args()
    audit(args.out, args.input, args.judgments, args.truth)
