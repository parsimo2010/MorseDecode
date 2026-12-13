"""Check the independent weak-signal agreement against the sealed waveform.

Calibration and evaluation precede field extraction. Keep every failed or
unsupported proposal. A field model receives no text from a different reader
pair or previous catalog. Selection across overlapping cuts happens later.
"""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

from .adjudicate import open_db
from .corroboration import Confidence
from .coverage import compressed, write_line
from .faint_review import LIMIT, retained, review
from .pair_reads import PACKS, lookup
from .publish import write
from .resolve import folder, load_json
from .survey import ROOT, digest


def initialize(directory, model, pair="gh"):
    global BLIND, CONNECTION, VETO, REVIEW, RETAIN
    CONNECTION = open_db(directory / ("frozen-" + pair + ".sqlite3"))
    CONNECTION.execute("PRAGMA cache_size=-20000")
    BLIND = directory / "blind/audio"
    if pair == "op":
        from . import timing_review

        REVIEW = timing_review.review
        if "point" in model:
            from . import timing_extension

            VETO = timing_review.load_models(model["models"]), model["point"]
            RETAIN = timing_extension.retained
        else:
            VETO = timing_review.load_models(model)
            RETAIN = timing_review.retained
    else:
        VETO = Confidence(model)
        REVIEW, RETAIN = review, retained


def reconcile(ident):
    duration, g, h = lookup(CONNECTION, ident)
    row = REVIEW(g, h, duration, BLIND / (ident + ".wav"))
    row["attempts"] = [len(g["chars"]), len(h["chars"])]
    kept = RETAIN(row, VETO)
    return row, kept


def calibration(path, audit, timing=False):
    record = load_json(audit)
    if timing:
        from . import timing_review

        if (
            record["veto"] != digest(path)
            or record["limit"] != timing_review.LIMIT
            or record["gap_limit"] != timing_review.GAP
            or record["first_seed"] != timing_review.DIVIDE
            or record["review"] != digest(ROOT / "timing_review.py")
            or record["methods"]
            != {
                name: digest(ROOT / (name + ".py"))
                for name in ("consensus", "corroboration", "faint_review")
            }
        ):
            raise ValueError("Timing model, thresholds or signal processing changed")
        return load_json(path)
    if (
        record["veto"] != digest(path)
        or record["limit"] != LIMIT
        or record["review"] != digest(ROOT / "faint_review.py")
    ):
        raise ValueError("Changed model, threshold or signal processing")
    return load_json(path)


def observations(directory, freeze, pack, pair="gh"):
    expected = load_json(freeze)
    with closing(open_db(directory / ("frozen-" + pair + ".sqlite3"))) as db:
        meta = json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])
        if meta != expected or meta["readers"] != pair or meta["survey"] != pack:
            raise ValueError("Changed blind observation pack")
        ids = [
            row[0] for row in db.execute("SELECT id FROM recordings WHERE synthetic=0 ORDER BY rowid")
        ]
    if not ids or len(ids) != expected["channels"]:
        raise ValueError("Incomplete physical survey")
    return ids


def collect(results, raw_path, kept_path, pair="gh"):
    raw_totals, totals, failed = Counter(), Counter(), Counter()
    with compressed(raw_path) as first, compressed(kept_path) as final:
        for raw, kept in results:
            if raw["id"] != kept["id"]:
                raise ValueError("Changed blind identifier")
            for count, entry in ((raw_totals, raw), (totals, kept)):
                count.update(
                    dict(
                        windows=1,
                        **{
                            "heard_" + name: int(attempts > 0)
                            for name, attempts in zip(pair, raw["attempts"], strict=True)
                        },
                        detected=int(bool(entry["agreed"])),
                        groups=len(entry["agreed"]),
                        keys=sum(len(g["keys"]) for g in entry["agreed"]),
                    )
                )
            failed.update(raw["reasons"])
            write_line(first, raw)
            write_line(final, kept)
            if totals["windows"] % 5000 == 0:
                print(totals["windows"], totals["keys"], "of", raw_totals["keys"], flush=True)
    return raw_totals, totals, failed


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", choices=PACKS, required=True)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--timing", action="store_true")
    p.add_argument(
        "--expanded", action="store_true", help="Use the registered extended timing calibration"
    )
    args = p.parse_args()
    pair, stem = ("op", "timing") if args.timing else ("gh", "faint")
    if args.expanded and not args.timing:
        p.error("Expanded calibration requires --timing")
    rule = "timing-expanded" if args.expanded else stem
    model = ROOT / (rule + "-veto.json")
    test = ROOT / (rule + "-check.json")
    if args.expanded:
        from . import timing_confirm

        # The initial choice did not meet its minimum precision. The same
        # model uses the independently confirmed, stricter point only.
        data = timing_confirm.verified_model(model, timing_confirm.TEST)
    else:
        data = calibration(model, test, args.timing)
    directory = folder(args.out, args.name)
    freeze = ROOT / (args.name + "-" + pair + "-read-lock.json")
    ids = observations(directory, freeze, args.name, pair)
    raw_path = directory / (stem + "-proposed.jsonl.gz")
    kept_path = directory / (stem + ".jsonl.gz")
    with ProcessPoolExecutor(
        args.workers, initializer=initialize, initargs=(directory, data, pair)
    ) as pool:
        results = pool.map(reconcile, ids, chunksize=8, buffersize=32)
        raw_totals, totals, failed = collect(results, raw_path, kept_path, pair)
    if totals["windows"] != len(ids) or totals["keys"] > raw_totals["keys"]:
        raise ValueError("Unexpected coverage")
    base = dict(name=args.name, reader_lock=digest(freeze), items=len(ids))
    write(
        directory / (stem + "-proposed.json"),
        dict(**base, ledger_sha256=digest(raw_path), totals=raw_totals, reasons=failed),
    )
    report = dict(
        **base,
        ledger_sha256=digest(kept_path),
        totals=totals,
        input_ledger=digest(raw_path),
        model=digest(model),
        test=digest(test),
        limit=load_json(test)["limit"],
    )
    if args.timing:
        report["calibration"] = rule
        report["gap_limit"] = load_json(test)["gap_limit"]
    if args.expanded:
        report["confirmation"] = digest(timing_confirm.TEST)
        report["limit"], report["gap_limit"] = data["point"]
    write(directory / (stem + ".json"), report)
    print(totals, flush=True)


if __name__ == "__main__":
    main()
