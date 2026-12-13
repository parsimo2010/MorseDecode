"""Independent confirmation after rejecting the first extended timing threshold."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import timing_extension as extension
from . import timing_review as original
from .coverage import compressed, write_line
from .evidence_package import check, write_part
from .pair_reads import read_pack, verify
from .publish import TAG, write
from .read_audit import compare, strata
from .resolve import load_json
from .survey import ROOT, digest

FIRST = 941231
POINT = (0.98, 0.98)
COUNT = 2 * original.N
MODEL = ROOT / "timing-expanded-veto.json"
TEST = ROOT / "timing-confirm-check.json"


def locked():
    previous = ROOT / "timing-expanded-check.json"
    extension.verified_model(MODEL, previous)
    if extension.eligible(
        defaultdict(
            Counter, {k: Counter(v) for k, v in load_json(previous)["measurements"]["retained"].items()}
        )
    ):
        raise ValueError("The first extended confirmation was expected to fail")
    return dict(
        first_seed=FIRST,
        count=COUNT,
        limit=POINT[0],
        gap_limit=POINT[1],
        veto=digest(MODEL),
        previous=digest(previous),
        methods=extension.methods() | {"timing_confirm": digest(Path(__file__))},
        registration=digest(ROOT / "timing-confirm.md"),
    )


def verified_model(path, audit):
    result = load_json(audit)
    if any(result[name] != value for name, value in locked().items()) or digest(path) != result["veto"]:
        raise ValueError("Changed reader inputs or thresholds")
    scores = defaultdict(Counter, {k: Counter(v) for k, v in result["measurements"]["retained"].items()})
    if (
        scores["total"]["windows"] != COUNT
        or scores["negative"]["windows"] != 450
        or not extension.eligible(scores)
    ):
        raise ValueError("Confirmation did not pass")
    return dict(models=load_json(path), point=POINT)


def confirm(work, workers):
    spec = locked()
    folder = work / "reader-confirm"
    n, sha = (folder / "ready").read_text().split()
    filenames = [work / ("reader-" + s) / "reader-confirm-reads.jsonl.gz" for s in "op"]
    checksums = [digest(path) for path in filenames]
    if len(set(checksums)) != 2 or int(n) != COUNT:
        raise ValueError("Different readers and complete controls required")
    passes = []
    for path in filenames:
        rows = {}
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in rows:
                raise ValueError("Duplicate copy")
            rows[row["id"]] = row
        passes.append(rows)
    if (
        len(passes[0]) != COUNT
        or passes[0].keys() != passes[1].keys()
        or checksums != [digest(p) for p in filenames]
    ):
        raise ValueError("Independent readings differ in coverage or changed")
    frozen = dict(passes=checksums, controls=sha, **spec)
    seal = folder / "timing-freeze.json"
    if seal.exists() and load_json(seal) != frozen:
        raise ValueError("Confirmation already frozen under different inputs")
    write(seal, frozen)
    key = folder / "truth.jsonl"
    check(key, sha)
    truth = list(map(json.loads, key.read_bytes().splitlines()))
    if [r["seed"] for r in truth] != list(range(FIRST, FIRST + COUNT)) or {
        r["id"] for r in truth
    } != passes[0].keys():
        raise ValueError("Inconsistent confirmation key")
    models = original.load_models(load_json(MODEL))
    prior = original.load_models(load_json(ROOT / "timing-veto.json"))
    ledger = folder / "evidence.jsonl.gz"
    jobs = (
        (folder / "audio" / (r["id"] + ".wav"), passes[0][r["id"]], passes[1][r["id"]]) for r in truth
    )
    counts = defaultdict(lambda: defaultdict(Counter))
    with compressed(ledger) as dst, ProcessPoolExecutor(workers) as pool:
        results = pool.map(original.trial, jobs, chunksize=4, buffersize=24)
        for i, (target, row) in enumerate(zip(truth, results, strict=True), 1):
            if row["id"] != target["id"]:
                raise ValueError("Unexpected control order")
            kept = extension.retained(row, (models, POINT))
            stages = dict(proposed=row, previous=original.retained(row, prior), retained=kept)
            for name, record in stages.items():
                stats = compare([g["keys"] for g in record["agreed"]], target["keys"])
                for tag in strata(target):
                    counts[name][tag].update(stats)
            write_line(dst, stages)
            if i % 500 == 0:
                print(i, flush=True)
    if any(r["total"]["windows"] != COUNT or r["negative"]["windows"] != 450 for r in counts.values()):
        raise ValueError("Incomplete controls")
    data = dict(
        **frozen,
        measurements=counts,
        ledger=digest(ledger),
        passed=bool(extension.eligible(counts["retained"])),
    )
    if TEST.exists() and load_json(TEST) != data:
        raise ValueError("Refusing to overwrite previous confirmation")
    write(TEST, data)
    for name, r in counts.items():
        k = r["keyed"]
        print(
            name,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            k["unread_between"],
            r["negative"]["detected"],
            r["weak"]["verified"],
            r["timing:hesitation"]["verified"],
            r["timing:erratic"]["verified"],
        )
    if data["passed"]:
        verified_model(MODEL, TEST)
    print("passed", data["passed"], flush=True)


def archive(work, assets):
    result = load_json(TEST)
    previous = load_json(ROOT / "timing-expanded-check.json")
    sources = {}
    for folder, record in [("reader-timing-more", previous["freeze"]), ("reader-confirm", result)]:
        for s, code in zip("op", record["passes"], strict=True):
            path = work / ("reader-" + s) / (folder + "-reads.jsonl.gz")
            check(path, code)
            sources[path.relative_to(work).as_posix()] = path
        path = work / folder
        check(path / "truth.jsonl", record["controls"])
        for f in sorted(path.glob("*.json*")):
            if f.is_file() and f.suffix in (".gz", ".json", ".jsonl") and f.name != "empty.jsonl.gz":
                sources[f.relative_to(work).as_posix()] = f
    check(work / "reader-confirm/evidence.jsonl.gz", result["ledger"])
    inputs = extension.inputs(work)
    if previous["fit"]["inputs"] != inputs:
        raise ValueError("Changed training evidence")
    path = work / "reader-timing-more/timing-proposals.json"
    check(path.with_suffix(".jsonl.gz"), load_json(path)["ledger"])
    part = write_part(assets / "review-cw-op-extension.zip", sources)
    write(ROOT / "readers-op-extension.json", dict(tag=TAG, parts=[part]))
    print(part["asset"], part["size"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--archive", type=Path)
    args = p.parse_args()
    if args.archive:
        archive(args.work, args.archive)
    else:
        confirm(args.work, args.workers)
