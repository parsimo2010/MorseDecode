"""Assess acceptance, symbol integrity and gap decisions on known blind controls by condition."""

import argparse
import json
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from .adjudicate import check_copy, open_db
from .consensus import valid
from .coverage import read_line
from .pair_reads import lookup
from .resolve import load_json
from .survey import ROOT, digest


def strata(row):
    yield "total"
    if not row["keys"]:
        yield "negative"
        yield "negative:" + row.get("type", "unknown")
        return
    yield "keyed"
    snr = row["snr"]
    speed = row["wpm"]
    yield "level:" + str(snr)
    yield "speed:" + str(speed)
    yield "timing:" + str(row["jitter"] if "jitter" in row else row["style"])
    if snr <= 1:
        yield "weak"
    if snr <= -5:
        yield "very-weak"
    if speed <= 10:
        yield "slow"
    if speed >= 45:
        yield "fast"
    if snr <= 1 and (speed <= 10 or speed >= 45):
        yield "weak-at-speed-extremes"


def compare(groups, keys):
    count = Counter(windows=1, detected=int(bool(groups)), expected=len(keys))
    correct = 0
    for g in groups:
        values, _ = check_copy(g, keys)
        count.update(values)
        ok = values["verified"] == len(g) and not values["wrong_gap"] and not values["unread_between"]
        count.update(groups=1, exact_groups=int(ok))
        correct += int(ok)
    count["any_exact"] += int(correct > 0)
    return count


def summarize(directory):
    report = load_json(directory / "control-judgments.json")
    ledger = directory / "control-judgments.jsonl.gz"
    if digest(ledger) != report["ledger_sha256"]:
        raise ValueError("Changed control pass")
    totals = defaultdict(lambda: defaultdict(Counter))
    with closing(open_db(directory / "frozen.sqlite3")) as db:
        for item in read_line(ledger):
            truth = item["expected"]
            row = item["reading"]
            sec, a, b = lookup(db, row["id"])
            for pass_name, trial in (("A", a), ("B", b), ("paired", row)):
                if pass_name == "paired":
                    groups = [g["keys"] for g in trial["agreed"]]
                else:
                    # Reader-level integrity counts use all nominally confident marks.
                    # Do not infer continuity across gaps in rejected copy.
                    groups = []
                    group = []
                    for c in trial["chars"]:
                        if valid(c, sec):
                            if group:
                                groups.append(group)
                            group = []
                            continue
                        group.append(c)
                    if group:
                        groups.append(group)
                counts = compare(groups, truth["keys"])
                for tag in strata(truth):
                    totals[pass_name][tag].update(counts)
    return dict(
        source=report["name"],
        reader_lock=report["reader_lock"],
        decisions=report["ledger_sha256"],
        measurements=totals,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    result = summarize(args.directory)
    path = args.out or ROOT / (result["source"] + "-read-audit.json")
    path.write_bytes((json.dumps(result, indent=2, sort_keys=True) + "\n").encode())
    for name, groups in result["measurements"].items():
        for kind, row in sorted(groups.items()):
            if (
                kind.startswith("speed:")
                or kind.startswith("level:")
                or kind.startswith("timing:")
                or kind
                in {"negative", "keyed", "weak", "slow", "fast", "very-weak", "weak-at-speed-extremes"}
            ):
                print(
                    name,
                    kind,
                    f"heard={row['detected']}/{row['windows']}",
                    f"verified={row['verified']}/{row['accepted']}/{row['expected']}",
                    f"spacing-errors={row['wrong_gap']}/{row['gaps']}",
                    f"exact={row['exact_groups']}/{row['groups']}",
                )


if __name__ == "__main__":
    main()
