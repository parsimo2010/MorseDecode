"""Account for timed symbols at each step, before applying a joint confidence cutoff."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .adjudicate import check_copy
from .consensus import matching, valid
from .coverage import read_line
from .evidence_package import check
from .pair_reads import read_pack, verify
from .publish import write
from .read_audit import strata
from .resolve import load_json
from .survey import ROOT, digest


def validated_copies(work, name, pair, record):
    passes = []
    folder = work / name
    count = int((folder / "ready").read_text().split()[0])
    if len(record["passes"]) != 2 or len(set(record["passes"])) != 2:
        raise ValueError("Expected two independent reader hashes")
    for reader, code in zip(pair, record["passes"], strict=True):
        file = work / ("reader-" + reader) / (name + "-reads.jsonl.gz")
        check(file, code)
        lines = {}
        for row, _ in read_pack(file):
            verify(row, 40)
            if row["id"] in lines:
                raise ValueError("Duplicate WAV")
            lines[row["id"]] = row
        if len(lines) != count or passes and passes[0].keys() != lines.keys():
            raise ValueError("Incomplete challenge")
        passes.append(lines)
    check(folder / "truth.jsonl", record["controls"])
    truth = list(map(json.loads, (folder / "truth.jsonl").read_bytes().splitlines()))
    if len(truth) != count or {c["id"] for c in truth} != passes[0].keys():
        raise ValueError("Mismatched answer key")
    return truth, passes


def traced(keys, truth):
    """One-to-one correspondence of symbol, extent, and every physical pulse."""
    if not truth:
        return set()
    from bisect import bisect_left

    from .consensus import start

    times = [start(k) for k in truth]
    found = set()
    for k in keys:
        if not k.get("marks") or not k.get("symbol"):
            continue
        i = bisect_left(times, start(k))
        choices = [j for j in (i - 1, i) if 0 <= j < len(times) and j not in found]
        if not choices:
            continue
        j = min(choices, key=lambda t: abs(times[t] - start(k)))
        if abs(times[j] - start(k)) > 0.035:
            continue
        # Alignment precedes spacing. Isolated symbol verification has no gap.
        if check_copy([dict(k, space=False)], [truth[j]])[0]["verified"]:
            found.add(j)
    return found


def breakdown(a, b, truth, sets):
    original = [r["chars"] for r in (a, b)]
    eligible = [[k for k in ks if not valid(k, 40)] for ks in original]
    attempts = [traced(ks, truth) for ks in original]
    ready = [traced(ks, truth) for ks in eligible]
    paired = matching(a, b, 40)[0]
    counts = Counter(
        windows=1,
        expected=len(truth),
        first_attempt=len(attempts[0]),
        second_attempt=len(attempts[1]),
        any_attempt=len(attempts[0] | attempts[1]),
        shared_attempt=len(attempts[0] & attempts[1]),
        first_eligible=len(ready[0]),
        second_eligible=len(ready[1]),
        shared_eligible=len(ready[0] & ready[1]),
        aligned=len(traced(paired, truth)),
        eligible_first_total=len(eligible[0]),
        eligible_second_total=len(eligible[1]),
        aligned_total=len(paired),
    )
    for group, rows in sets.items():
        keys = [k for g in rows for k in g["keys"]]
        counts[group] = len(traced(keys, truth))
        counts[group + "_total"] = len(keys)
    return counts


def run(work):
    name = "reader-confirm"
    record = load_json(ROOT / "timing-confirm-check.json")
    truth, passes = validated_copies(work, name, "op", record)
    path = work / name / "evidence.jsonl.gz"
    check(path, record["ledger"])
    counts = defaultdict(Counter)
    for t, stages in zip(truth, read_line(path), strict=True):
        if set(stages) != {"proposed", "previous", "retained"} or any(
            s["id"] != t["id"] for s in stages.values()
        ):
            raise ValueError("Control order changed")
        row = breakdown(
            *(p[t["id"]] for p in passes), t["keys"], {k: z["agreed"] for k, z in stages.items()}
        )
        for key in strata(t):
            counts[key].update(row)
    for key, state in counts.items():
        for tag in ("proposed", "previous", "retained"):
            ref = record["measurements"][tag][key]
            if state[tag] != ref.get("verified", 0) or state[tag + "_total"] != ref.get("accepted", 0):
                raise ValueError("Inconsistent verification counts")
    write(
        ROOT / "timing-ceiling.json",
        dict(confirmation=digest(ROOT / "timing-confirm-check.json"), counts=counts),
    )
    names = (
        "expected",
        "any_attempt",
        "shared_attempt",
        "shared_eligible",
        "aligned",
        "proposed",
        "retained",
    )
    print(*names)
    for key in (
        "keyed",
        "weak",
        "level:-8",
        "level:-5",
        "level:-2",
        "level:1",
        "slow",
        "fast",
        "timing:erratic",
        "timing:hesitation",
    ):
        print(key, *(counts[key][k] for k in names))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    run(parser.parse_args().work)
