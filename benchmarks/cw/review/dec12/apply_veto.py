"""Apply the preregistered extra-key veto after blind waveform reconciliation."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import supplement as review
from .consensus import Evidence, samples
from .corroboration import Confidence, Witnesses, veto
from .coverage import compressed, read_line, write_line
from .pair_reads import PACKS, lookup
from .publish import write
from .resolve import load_json
from .survey import ROOT, digest

MODEL = None
LIMIT = None


def initialize(folder, limit, model):
    global LIMIT, MODEL
    LIMIT = limit
    MODEL = Confidence(model)
    review.initialize(folder)


def proposals(rows):
    # Do not send all six complete copies to every process over the worker pipe.
    for row in rows:
        yield row["id"], row["agreed"]


def apply(job):
    ident, groups = job
    kept = []
    scores = []
    if groups:
        time, a, b = lookup(review.DBS[0], ident)
        other, c, d = lookup(review.DBS[1], ident)
        if time != other:
            raise ValueError("Different duration")
        data = Witnesses(
            dict(a=a, b=b, c=c, d=d),
            time,
            lambda: Evidence(samples(review.AUDIO / (ident + ".wav"), ident)),
        )
        for index, group in enumerate(groups):
            p = [MODEL.score(x) for x in data.group(group)]
            retained = list(veto(group, p, LIMIT))
            for g in retained:
                g["unfiltered_group"] = index
            kept.extend(retained)
            scores.append([round(s, 7) for s in p])
    return dict(id=ident, agreed=kept, scores=scores)


def run(folder, name, workers, controls=False):
    locks = review.lock_readers(folder, name)
    model = ROOT / "veto.json"
    check = ROOT / "veto-check.json"
    rule = load_json(check)
    if rule["model"] != digest(model) or rule["limit"] != 0.99:
        raise ValueError("Unchecked decision rule")
    suffix = "-controls" if controls else ""
    src = folder / ("supplement" + suffix + ".jsonl.gz")
    info = load_json(folder / ("supplement" + suffix + ".json"))
    if info["ledger_sha256"] != digest(src):
        raise ValueError("Provisional groups changed")
    dst = folder / ("corroborated" + suffix + ".jsonl.gz")
    if controls:
        if digest(folder / "controls.jsonl") != locks[""]["controls_sha256"]:
            raise ValueError("Changed control labels")
        with (folder / "controls.jsonl").open("rb") as f:
            truth = {r["id"]: r for r in map(json.loads, f)}
        audit = defaultdict(lambda: defaultdict(Counter))
    counters = Counter()
    with (
        ProcessPoolExecutor(
            workers, initializer=initialize, initargs=(folder, rule["limit"], load_json(model))
        ) as pool,
        compressed(dst) as out,
    ):
        original = read_line(src) if controls else None
        for row in pool.map(apply, proposals(read_line(src)), chunksize=32, buffersize=16):
            if controls:
                raw = next(original)
                if raw["id"] != row["id"]:
                    raise ValueError("Missing proposal")
                review.score(dict(row, pairs=raw["pairs"]), truth.pop(row["id"]), audit)
            counters.update(
                windows=1,
                proposed=sum(len(ps) for ps in row["scores"]),
                supported=int(bool(row["agreed"])),
                groups=len(row["agreed"]),
                keys=sum(len(g["keys"]) for g in row["agreed"]),
            )
            write_line(out, row)
            if counters["windows"] % 10000 == 0:
                print(dict(counters), flush=True)
    if (
        counters["windows"] != info["totals"]["windows"]
        or counters["proposed"] != info["totals"]["keys"]
    ):
        raise ValueError("Incomplete veto measurements")
    report = dict(
        name=name,
        ledger_sha256=digest(dst),
        input_ledger=digest(src),
        reader_lock=info["reader_lock"],
        extra_lock=info["extra_lock"],
        model=digest(model),
        test=digest(check),
        threshold=rule["limit"],
        totals=counters,
    )
    if controls:
        if truth:
            raise ValueError("Missing controls")
        report["measurements"] = audit
        write(ROOT / (name + "-corroborated-audit.json"), report)
        print(
            "extra", dict(audit["extra"]["keyed"]), dict(audit["extra"].get("negative", {})), flush=True
        )
    write(folder / ("corroborated" + suffix + ".json"), report)
    print(counters, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", choices=PACKS, required=True)
    p.add_argument("--workers", type=int, default=3)
    opts = p.parse_args()
    folder = opts.out if opts.name == "primary" else opts.out / opts.name
    if (folder / "controls.jsonl").is_file():
        run(folder, opts.name, opts.workers, True)
    run(folder, opts.name, opts.workers)
