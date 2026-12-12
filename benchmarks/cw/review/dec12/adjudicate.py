"""Score the blind controls, or log every RF attempt with mark-level agreements and exclusions."""

import argparse
import bisect
import json
import sqlite3
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

from .consensus import end, examine, start
from .coverage import compressed, write_line
from .pair_reads import lookup
from .survey import ROOT, digest

PACKS = ("primary", "deep", "transient", "burst")
OBSERVATIONS = None
BLIND = None


def check_copy(keys, actual):
    """Compare transcription and key-down/key-up boundaries. Score split or lost keys separately."""
    stamps = [start(c) for c in actual]
    used = set()
    errors = []
    result = Counter()
    previous = None
    before_space = False
    for key in keys:
        t = start(key)
        j = bisect.bisect_left(stamps, t)
        possible = [k for k in (j - 1, j) if 0 <= k < len(stamps) and k not in used]
        nearest = min(possible, key=lambda k: abs(t - stamps[k]), default=None)
        match = None
        if nearest is not None:
            known = actual[nearest]
            if abs(t - start(known)) <= 0.035 and abs(end(key) - end(known)) <= 0.035:
                match = nearest
                used.add(match)
        result["accepted"] += 1
        why = []
        if match is None:
            result["wrong_extent"] += 1
            why.append("extent")
        else:
            known = actual[match]
            if key["symbol"] != known["symbol"]:
                result["wrong_symbol"] += 1
                why.append("symbol")
            elif len(key["marks"]) != len(known["marks"]) or any(
                abs(p - q) > 0.035 for a, b in zip(key["marks"], known["marks"]) for p, q in zip(a, b)
            ):
                result["wrong_pulse"] += 1
                why.append("internal-edge")
            else:
                result["verified"] += 1
            if previous is not None:
                if previous + 1 != match:
                    result["unread_between"] += max(0, match - previous - 1)
                    why.append("missed-code")
                else:
                    result["gaps"] += 1
                    if bool(before_space) != bool(known["word_before"]):
                        result["wrong_gap"] += 1
                        why.append("space")
        if why:
            errors.append([round(t, 4), key["symbol"], match, why])
        previous = match
        before_space = key["space"]
    return result, errors


def open_db(path):
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def initialize(folder):
    global OBSERVATIONS, BLIND
    OBSERVATIONS = open_db(folder / "frozen.sqlite3")
    OBSERVATIONS.execute("PRAGMA cache_size=-30000")
    BLIND = folder / "blind/audio"


def reconcile(ident):
    duration, a, b = lookup(OBSERVATIONS, ident)
    return examine(a, b, duration, BLIND / (ident + ".wav"))


def calibration(results, controls, output):
    report = defaultdict(lambda: defaultdict(Counter))
    with compressed(output) as dst:
        for row in results:
            ref = controls[row["id"]]
            count = Counter(
                trials=1,
                expected=len(ref["keys"]),
                runs=len(row["agreed"]),
                detected=int(bool(row["agreed"])),
            )
            problems = []
            for group in row["agreed"]:
                stats, errors = check_copy(group["keys"], ref["keys"])
                count.update(stats)
                problems.extend(errors)
            kind = ref.get("type", ref.get("style", "unknown"))
            for label, value in (("type", kind), ("all", "total")):
                report[label][value].update(count)
            if ref["keys"]:
                for label in ("snr", "wpm", "style", "jitter", "seconds"):
                    if label in ref:
                        report[label][str(ref[label])].update(count)
                report["positives"]["total"].update(count)
                report["snr_by_speed"][f"{ref['snr']}dB-{ref['wpm']}wpm"].update(count)
            else:
                report["negatives"]["total"].update(count)
            write_line(dst, dict(expected=ref, reading=row, counts=count, errors=problems))
    return dict(report)


def field(results, output):
    totals = Counter()
    reasons = Counter()
    skipped = Counter()
    gaps = Counter()
    t = time.monotonic()
    with compressed(output) as dst:
        for row in results:
            totals.update(
                dict(
                    windows=1,
                    heard_a=int(row["attempts"][0] > 0),
                    heard_b=int(row["attempts"][1] > 0),
                    paired=row["paired"],
                    supported=int(bool(row["agreed"])),
                    groups=len(row["agreed"]),
                    keys=sum(len(g["keys"]) for g in row["agreed"]),
                )
            )
            reasons.update(row["reasons"])
            skipped.update(g["decision"] for g in row["excluded"])
            gaps.update(c["gap"] for g in row["agreed"] for c in g["keys"])
            write_line(dst, row)
            if totals["windows"] % 5000 == 0:
                print(dict(totals), round(time.monotonic() - t, 1), flush=True)
    return dict(totals=totals, different=reasons, excluded=skipped, gaps=gaps)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", choices=PACKS, required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--controls", action="store_true")
    args = p.parse_args()
    folder = args.out if args.name == "primary" else args.out / args.name
    with closing(open_db(folder / "frozen.sqlite3")) as db:
        freeze = ROOT / (args.name + "-read-lock.json")
        meta = json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])
        if meta != json.loads(freeze.read_bytes()):
            raise ValueError("Changed frozen inputs")
        ids = [
            r[0]
            for r in db.execute(
                "SELECT id FROM recordings WHERE synthetic=? ORDER BY rowid", (int(args.controls),)
            )
        ]
    if not ids:
        raise ValueError("No eligible recordings")
    report = dict(name=args.name, reader_lock=digest(freeze), items=len(ids))
    with ProcessPoolExecutor(args.workers, initializer=initialize, initargs=(folder,)) as pool:
        results = pool.map(reconcile, ids, chunksize=16)
        if args.controls:
            with (folder / "controls.jsonl").open("rb") as src:
                controls = {r["id"]: r for r in map(json.loads, src)}
            if set(controls) != set(ids) or digest(folder / "controls.jsonl") != meta["controls_sha256"]:
                raise ValueError("Changed calibration truth")
            path = folder / "control-judgments.jsonl.gz"
            report.update(calibration(results, controls, path))
            print(json.dumps(report["type"], indent=2))
        else:
            path = folder / "decisions.jsonl.gz"
            report.update(field(results, path))
            print(report["totals"], flush=True)
        report["ledger_sha256"] = digest(path)
        path.with_suffix("").with_suffix(".json").write_bytes(
            (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
        )


if __name__ == "__main__":
    main()
