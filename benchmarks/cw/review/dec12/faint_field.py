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


def initialize(directory, model):
    global BLIND, CONNECTION, VETO
    CONNECTION = open_db(directory / "frozen-gh.sqlite3")
    CONNECTION.execute("PRAGMA cache_size=-20000")
    BLIND = directory / "blind/audio"
    VETO = Confidence(model)


def reconcile(ident):
    duration, g, h = lookup(CONNECTION, ident)
    row = review(g, h, duration, BLIND / (ident + ".wav"))
    row["attempts"] = [len(g["chars"]), len(h["chars"])]
    kept = retained(row, VETO)
    return row, kept


def calibration(path, audit):
    record = load_json(audit)
    if (
        record["veto"] != digest(path)
        or record["limit"] != LIMIT
        or record["review"] != digest(ROOT / "faint_review.py")
    ):
        raise ValueError("Changed model, threshold or signal processing")
    return load_json(path)


def observations(directory, freeze, pack):
    expected = load_json(freeze)
    with closing(open_db(directory / "frozen-gh.sqlite3")) as db:
        meta = json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])
        if meta != expected or meta["readers"] != "gh" or meta["survey"] != pack:
            raise ValueError("Changed blind observation pack")
        ids = [
            row[0] for row in db.execute("SELECT id FROM recordings WHERE synthetic=0 ORDER BY rowid")
        ]
    if not ids or len(ids) != expected["channels"]:
        raise ValueError("Incomplete physical survey")
    return ids


def collect(results, raw_path, kept_path):
    raw_totals, totals, failed = Counter(), Counter(), Counter()
    with compressed(raw_path) as first, compressed(kept_path) as final:
        for raw, kept in results:
            if raw["id"] != kept["id"]:
                raise ValueError("Changed blind identifier")
            for count, entry in ((raw_totals, raw), (totals, kept)):
                count.update(
                    dict(
                        windows=1,
                        heard_g=int(raw["attempts"][0] > 0),
                        heard_h=int(raw["attempts"][1] > 0),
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
    args = p.parse_args()
    model = ROOT / "faint-veto.json"
    test = ROOT / "faint-check.json"
    data = calibration(model, test)
    directory = folder(args.out, args.name)
    freeze = ROOT / (args.name + "-gh-read-lock.json")
    ids = observations(directory, freeze, args.name)
    raw_path = directory / "faint-proposed.jsonl.gz"
    kept_path = directory / "faint.jsonl.gz"
    with ProcessPoolExecutor(args.workers, initializer=initialize, initargs=(directory, data)) as pool:
        results = pool.map(reconcile, ids, chunksize=8, buffersize=32)
        raw_totals, totals, failed = collect(results, raw_path, kept_path)
    if totals["windows"] != len(ids) or totals["keys"] > raw_totals["keys"]:
        raise ValueError("Unexpected coverage")
    base = dict(name=args.name, reader_lock=digest(freeze), items=len(ids))
    write(
        directory / "faint-proposed.json",
        dict(**base, ledger_sha256=digest(raw_path), totals=raw_totals, reasons=failed),
    )
    report = dict(
        **base,
        ledger_sha256=digest(kept_path),
        totals=totals,
        input_ledger=digest(raw_path),
        model=digest(model),
        test=digest(test),
        limit=LIMIT,
    )
    write(directory / "faint.json", report)
    print(totals, flush=True)


if __name__ == "__main__":
    main()
