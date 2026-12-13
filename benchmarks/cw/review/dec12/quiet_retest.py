"""A pre-registered follow-up after a missed symbol between two confident keys."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import quiet_review as original
from .consensus import end, start
from .coverage import compressed, write_line
from .evidence_package import check, write_part
from .pair_reads import inputs, read_pack, verify
from .publish import TAG
from .quiet_evidence import method_files, trial_files
from .read_audit import compare, strata
from .reading_ceiling import breakdown, validated_copies
from .resolve import load_json
from .survey import ROOT, digest
from .timing_review import load_models

NAME = "reader-low-retest"
TOTAL = 3 * original.N
FIRST = 1083123
CONTROL = "e07ce4c9402047cf90567e890a8aff2755963d75d95b1b05f7d3585d063bb4c4"
CHECK = ROOT / "quiet-repeat-check.json"


def lock():
    cfg = original.LOW
    base = original.settings(cfg)
    initial = load_json(cfg.confirmation)
    if (
        any(initial[k] != v for k, v in base.items())
        or initial["passed"]
        or initial["measurements"]["retained"]["keyed"]["unread_between"] != 1
    ):
        raise ValueError("Unregistered starting results")
    return dict(
        previous=digest(cfg.confirmation),
        sources=digest(ROOT / "quiet-methods.json"),
        point=base["point"],
        veto=base["veto"],
        first_seed=FIRST,
        controls=CONTROL,
        expected=TOTAL,
        method=digest(Path(__file__)),
        registration=digest(ROOT / "quiet-retest.md"),
    )


def truncate(keys, gaps):
    """A guard on top of, and independent of, the fitted gap prediction."""
    result = list(gaps)
    for i, (a, b) in enumerate(zip(keys, keys[1:])):
        silence = start(b) - end(a)
        clock = 0.5 * (a["unit"] + b["unit"])
        if a["space"] or silence >= 4.6 * clock:
            result[i] = 0.0
    return result


def retained(row, model):
    classifiers, point = model
    ratings = list(original.scores(row, classifiers))
    revised = [
        (marks, truncate(g["keys"], gaps))
        for g, (marks, gaps) in zip(row["agreed"], ratings, strict=True)
    ]
    decisions = original.select_groups(original.LOW, row, revised, point)
    scores = [[[round(p, 7) for p in values] for values in pair] for pair in ratings]
    return dict(id=row["id"], agreed=decisions, scores=scores)


def accepted(results):
    counts = original.minimum(results["retained"])
    return all(
        v["total"]["windows"] == TOTAL and v["negative"]["windows"] == 675 for v in results.values()
    ) and original.eligible(counts)


def checked():
    report = load_json(CHECK)
    if (
        any(report[k] != value for k, value in lock().items())
        or not report["passed"]
        or not accepted(report["measurements"])
    ):
        raise ValueError("Missing or failed independent repeat")
    return load_models(load_json(original.LOW.model)), report["point"]


def confirm(work, assets, workers):
    registry = load_json(ROOT / "quiet-methods.json")
    method_files(original.LOW, work, registry)
    trial_files(original.LOW, work, registry)
    spec = lock()
    model = load_models(load_json(original.LOW.model)), spec["point"]
    directory = work / NAME
    files = inputs(work, NAME, "yz")
    codes = []
    for path in files:
        ids = set()
        codes.append(digest(path))
        for r, _ in read_pack(path):
            verify(r, 40)
            if r["id"] in ids:
                raise ValueError("Repeated control")
            ids.add(r["id"])
        if len(ids) != TOTAL:
            raise ValueError("Incomplete controls")
    frozen = dict(passes=codes, controls=CONTROL, first=FIRST, count=TOTAL)
    original.sealed(directory / "retest-freeze.json", frozen)
    truth, passes = validated_copies(work, NAME, "yz", frozen)
    if [r["seed"] for r in truth] != list(range(FIRST, FIRST + TOTAL)):
        raise ValueError("Unexpected challenge order")
    path = directory / "retest.jsonl.gz"
    stats = defaultdict(lambda: defaultdict(Counter))
    jobs = (
        ("yz", directory / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth
    )
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        for i, (t, row) in enumerate(
            zip(truth, pool.map(original.trial, jobs, chunksize=3, buffersize=24), strict=True), 1
        ):
            if row["id"] != t["id"]:
                raise ValueError("Wrong challenge")
            stages = dict(proposed=row, retained=retained(row, model))
            groups = {k: v["agreed"] for k, v in stages.items()}
            for tag, copy in groups.items():
                current = compare([g["keys"] for g in copy], t["keys"])
                for key in strata(t):
                    stats[tag][key].update(current)
            current = breakdown(*(p[t["id"]] for p in passes), t["keys"], groups)
            for key in strata(t):
                stats["coverage"][key].update(current)
            write_line(f, stages)
            if i % 500 == 0:
                print(i, flush=True)
    passed = accepted(stats)
    result = dict(**spec, freeze=frozen, ledger=digest(path), measurements=stats, passed=passed)
    original.sealed(CHECK, result)
    check(directory / "truth.jsonl", CONTROL)
    src = files + [directory / "truth.jsonl", directory / "retest-freeze.json", path]
    part = write_part(
        assets / "review-cw-yz-repeat.zip", {p.relative_to(work).as_posix(): p for p in src}
    )
    original.sealed(ROOT / "readers-yz-repeat.json", dict(tag=TAG, parts=[part]))
    print(stats["retained"]["keyed"], "passed", passed, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("assets", type=Path)
    p.add_argument("--workers", type=int, default=4)
    a = p.parse_args()
    confirm(a.work, a.assets, a.workers)
