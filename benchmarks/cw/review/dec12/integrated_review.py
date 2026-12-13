"""Fit and confirm independent low-speed copies without re-opening earlier reader studies."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import quiet_review as calibration
from .coverage import compressed, read_line, write_line
from .evidence_package import check
from .independent_copy import score
from .integrated_features import review
from .quiet_retest import truncate
from .read_audit import compare, strata
from .reading_ceiling import breakdown
from .resolve import load_json
from .survey import ROOT, digest
from .timing_review import load_models

STUDY = calibration.Study(
    "mn",
    "integrated",
    1147453,
    "fd9f34bb3da9235c43c94af09aa604a93f1ff4c13f7bc21445e65d90a9d676c8",
    1168397,
    "80cdf7cd0a988be87b28f629de3234ff8ffc4709b96da096a8f37e0a913060d7",
)
POINTS = [[0.999, 0.999], [0.998, 0.997], [0.996, 0.995], [0.994, 0.993]] + calibration.points()


def methods():
    return calibration.methods(STUDY) | {
        name: digest(ROOT / (name + ".py"))
        for name in ("integrated_features", "integrated_review", "quiet_retest")
    }


def proposals(job):
    source, a, b = job
    return review(a, b, 40, source)


def ratings(row, models):
    for g, (keys, gaps) in zip(row["agreed"], calibration.scores(row, models), strict=True):
        yield keys, truncate(g["keys"], gaps)


def retained(row, model):
    fitted, point = model
    values = list(ratings(row, fitted))
    groups = calibration.select_groups(STUDY, row, values, point)
    scores = [[[round(p, 7) for p in values] for values in pair] for pair in values]
    return dict(id=row["id"], agreed=groups, scores=scores)


def settings():
    data = load_json(STUDY.development)
    choice = data["choice"]
    grid = [calibration.minimum(x) for x in data["measurements"]]
    if (
        choice is None
        or data["points"] != POINTS
        or choice != calibration.choose(STUDY, grid)
        or data["first_seed"] != STUDY.dev
        or data["freeze"]["methods"] != methods()
        or data["veto"] != digest(STUDY.model)
    ):
        raise ValueError("Rejected or altered low-speed calibration")
    return dict(
        veto=digest(STUDY.model),
        development=digest(STUDY.development),
        first_seed=STUDY.test,
        point=POINTS[choice],
        methods=methods(),
        sources=digest(STUDY.path("methods.json")),
    )


def verify_test():
    info = load_json(STUDY.confirmation)
    retained_counts = calibration.minimum(info["measurements"]["retained"])
    if (
        any(info[k] != v for k, v in settings().items())
        or info["freeze"]["controls"] != STUDY.test_sha
        or not info["passed"]
        or not calibration.eligible(retained_counts)
        or retained_counts["total"]["windows"] != 2 * calibration.N
        or retained_counts["negative"]["windows"] != 450
    ):
        raise ValueError("No confirmed low-speed model")
    return load_models(load_json(STUDY.model)), info["point"]


def update(stats, t, counts):
    for key in strata(t):
        stats[key].update(counts)


def gather(work, workers, confirm=False):
    name = STUDY.final if confirm else STUDY.train
    if confirm:
        spec = settings()
        model = load_models(load_json(STUDY.model)), spec["point"]
    truth, readings, lock = calibration.challenge(STUDY, work, name)
    if confirm:
        registry = load_json(STUDY.path("methods.json"))
        if [registry[side]["ledger"] for side in STUDY.pair] != lock["passes"]:
            raise ValueError("Unregistered confirmation passes")
    jobs = ((work / name / "audio" / (t["id"] + ".wav"), *(r[t["id"]] for r in readings)) for t in truth)
    suffix = "evidence" if confirm else "proposals"
    path = work / name / f"integrated-{suffix}.jsonl.gz"
    results = defaultdict(lambda: defaultdict(Counter))
    with ProcessPoolExecutor(workers) as pool, compressed(path) as f:
        rows = pool.map(proposals, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Changed proposal order")
            if not confirm:
                write_line(f, row)
            else:
                stages = dict(proposed=row, retained=retained(row, model))
                groups = {s: x["agreed"] for s, x in stages.items()}
                for s, g in groups.items():
                    update(results[s], t, compare([part["keys"] for part in g], t["keys"]))
                update(
                    results["coverage"], t, breakdown(*(r[t["id"]] for r in readings), t["keys"], groups)
                )
                write_line(f, stages)
            if i % 500 == 0:
                print(i, flush=True)
    if not confirm:
        calibration.sealed(
            work / name / "integrated-proposals.json",
            dict(freeze=lock, ledger=digest(path), methods=methods()),
        )
        return
    for v in results.values():
        if v["total"]["windows"] != 2 * calibration.N or v["negative"]["windows"] != 450:
            raise ValueError("Incomplete low-speed evaluation")
    ok = calibration.eligible(results["retained"])
    calibration.sealed(
        STUDY.confirmation,
        dict(**spec, freeze=lock, ledger=digest(path), measurements=results, passed=ok),
    )
    print("passed", ok, results["retained"]["keyed"], results["retained"]["very-weak"])


def records(work):
    name = STUDY.train
    truth, _, lock = calibration.challenge(STUDY, work, name)
    meta = load_json(work / name / "integrated-proposals.json")
    if meta["freeze"] != lock or meta["methods"] != methods():
        raise ValueError("Calibration inputs changed")
    path = work / name / "integrated-proposals.jsonl.gz"
    check(path, meta["ledger"])
    for t, r in zip(truth, read_line(path), strict=True):
        if r["id"] != t["id"]:
            raise ValueError("Wrong proposal")
        yield t, r


def fit(work):
    from .corroboration import fit as train

    root = work / STUDY.train
    empty = root / "empty.jsonl.gz"
    with compressed(empty):
        pass
    with compressed(root / "marks.jsonl.gz") as marks, compressed(root / "gaps.jsonl.gz") as gaps:
        for target, row in records(work):
            if target["seed"] >= STUDY.dev:
                break
            for g, v in zip(row["agreed"], row["measurements"], strict=True):
                labels = calibration.labels(g, v, target["keys"])
                for f, observations in zip((marks, gaps), labels, strict=True):
                    write_line(f, dict(id=target["id"], seed=target["seed"], keys=observations))
    weights = {}
    for label in ("marks", "gaps"):
        file = root / (label + ".json")
        train(empty, root / (label + ".jsonl.gz"), file, validation_first=STUDY.dev)
        weights[label] = load_json(file)
    calibration.sealed(STUDY.model, weights)


def develop(work):
    root = work / STUDY.train
    weights = load_json(STUDY.model)
    for label in ("marks", "gaps"):
        if weights[label]["validation_first"] != STUDY.dev:
            raise ValueError("Fitted past calibration split")
        check(root / (label + ".jsonl.gz"), weights[label]["measurements"][1])
    models = load_models(weights)
    grid = [defaultdict(Counter) for _ in POINTS]
    for t, row in records(work):
        if t["seed"] < STUDY.dev:
            continue
        scores = list(ratings(row, models))
        for stats, point in zip(grid, POINTS, strict=True):
            kept = calibration.select_groups(STUDY, row, scores, point)
            update(stats, t, compare([g["keys"] for g in kept], t["keys"]))
    if any(r["total"]["windows"] != calibration.N or r["negative"]["windows"] != 225 for r in grid):
        raise ValueError("Incomplete calibration")
    choice = calibration.choose(STUDY, grid)
    calibration.sealed(
        STUDY.development,
        dict(
            freeze=load_json(root / "integrated-proposals.json"),
            first_seed=STUDY.dev,
            points=POINTS,
            measurements=grid,
            choice=choice,
            veto=digest(STUDY.model),
        ),
    )
    for index, data in enumerate(grid):
        print(index, calibration.eligible(data, True), data["keyed"], data["very-weak"])
    print("choice", choice)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    for cmd in ("prepare", "fit", "dev", "confirm"):
        part = commands.add_parser(cmd)
        part.add_argument("--work", type=Path, required=True)
        part.add_argument("--workers", type=int, default=3)
    read = commands.add_parser("read")
    read.add_argument("side", choices=list(STUDY.pair))
    read.add_argument("method", type=Path)
    read.add_argument("audio", type=Path)
    read.add_argument("output", type=Path)
    read.add_argument("--workers", type=int, default=3)
    read.add_argument("--expect", type=int, required=True)
    read.add_argument("--match")
    a = p.parse_args()
    if a.action == "read":
        score(a.audio, a.output, a.method, a.side, a.workers, a.expect, a.match)
    elif a.action == "fit":
        fit(a.work)
    elif a.action == "dev":
        develop(a.work)
    else:
        gather(a.work, a.workers, a.action == "confirm")


if __name__ == "__main__":
    main()
