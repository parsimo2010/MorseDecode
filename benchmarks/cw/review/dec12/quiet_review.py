"""Independent calibration of timed weak-signal agreements. See quiet-study.md."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import quiet_features
from . import timing_extension as timing
from .adjudicate import check_copy
from .coverage import compressed, read_line, write_line
from .evidence_package import check
from .pair_reads import read_pack, verify
from .publish import write
from .quiet_features import features
from .read_audit import compare, strata
from .reading_ceiling import breakdown, validated_copies
from .resolve import load_json
from .survey import ROOT, digest
from .timing_review import load_models

N = 1359
DEV = 961471 + 5 * N
TEST = 928351
PACKS = {
    "reader-quiet-more": (
        961471,
        6 * N,
        "3ac1c17d2f656bb50dec7f86789d59b029474017f3afd743528ae932c2c86480",
    ),
    "reader-quiet": (TEST, 2 * N, "ccab36576328c1cbb5beb648c29b32795ad9cbf0808016e38cd881a4ba15aca3"),
}
TRAIN, FINAL = PACKS
MODEL = ROOT / "quiet-veto.json"
DEVELOPMENT = ROOT / "quiet-development.json"
CONFIRM = ROOT / "quiet-check.json"
POINTS = [p for p in timing.POINTS if min(p) >= 0.95]


def methods():
    return (
        timing.methods()
        | {
            name: digest(ROOT / (name + ".py"))
            for name in (
                "quiet_review",
                "quiet_features",
                "reading_ceiling",
                "reader_controls",
                "independent_copy",
            )
        }
        | {"registration": digest(ROOT / "quiet-study.md")}
    )


def sealed(file, obj):
    if file.exists() and load_json(file) != obj:
        raise ValueError("Previous seal has different inputs or content")
    write(file, obj)


def challenge(work, name):
    first, count, code = PACKS[name]
    ids = set()
    hashes = []
    for side in "yz":
        path = work / ("reader-" + side) / (name + "-reads.jsonl.gz")
        current = set()
        hashes.append(digest(path))
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in current:
                raise ValueError("Duplicate challenge")
            current.add(row["id"])
        if len(current) != count or ids and ids != current:
            raise ValueError("Wrong control coverage")
        ids = current
    if len(set(hashes)) != 2:
        raise ValueError("Identical readers")
    frozen = dict(passes=hashes, controls=code, count=count, first=first)
    sealed(work / name / "quiet-freeze.json", frozen)
    truth, passes = validated_copies(work, name, "yz", frozen)
    if [t["seed"] for t in truth] != list(range(first, first + count)):
        raise ValueError("Challenge sequence changed")
    return truth, passes, frozen


def trial(job):
    path, a, b = job
    return quiet_features.review(a, b, 40, path)


def prepare(work, workers):
    truth, passes, frozen = challenge(work, TRAIN)
    root = work / TRAIN
    proposals = root / "quiet-proposals.jsonl.gz"
    jobs = ((root / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth)
    with compressed(proposals) as f, ProcessPoolExecutor(workers) as pool:
        rows = pool.map(trial, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Changed answer order")
            write_line(f, row)
            if i % 500 == 0:
                print(i, flush=True)
    sealed(
        root / "quiet-proposals.json", dict(freeze=frozen, ledger=digest(proposals), methods=methods())
    )


def records(work):
    root = work / TRAIN
    item = load_json(root / "quiet-proposals.json")
    truth, _, frozen = challenge(work, TRAIN)
    f = root / "quiet-proposals.jsonl.gz"
    check(f, item["ledger"])
    if item["freeze"] != frozen or item["methods"] != methods():
        raise ValueError("Review inputs changed")
    for t, row in zip(truth, read_line(f), strict=True):
        if row["id"] != t["id"]:
            raise ValueError("Inconsistent challenge order")
        yield t, row


def labels(group, v, truth):
    keys = group["keys"]
    marks = []
    gaps = []
    for i, (k, x) in enumerate(zip(keys, features(v), strict=True)):
        good = check_copy([k], truth)[0]["verified"] == 1
        marks.append(dict(x=x, ok=int(good)))
        if i + 1 < len(keys):
            pair = check_copy(keys[i : i + 2], truth)[0]
            if pair["verified"] == 2:
                gaps.append(dict(x=x, ok=int(pair["gaps"] == 1 and not pair["wrong_gap"])))
    return marks, gaps


def fit(work):
    from .corroboration import fit as train

    folder = work / TRAIN
    with compressed(folder / "empty.jsonl.gz"):
        pass
    with compressed(folder / "marks.jsonl.gz") as out, compressed(folder / "gaps.jsonl.gz") as boundary:
        for target, row in records(work):
            if target["seed"] >= DEV:
                break
            for g, v in zip(row["agreed"], row["measurements"], strict=True):
                for f, values in zip((out, boundary), labels(g, v, target["keys"]), strict=True):
                    write_line(f, dict(id=target["id"], seed=target["seed"], keys=values))
    data = {}
    for label in ("marks", "gaps"):
        path = folder / (label + ".json")
        train(folder / "empty.jsonl.gz", folder / (label + ".jsonl.gz"), path, validation_first=DEV)
        data[label] = load_json(path)
        print(label, data[label]["positives"], data[label]["samples"])
    sealed(MODEL, data)


def scores(row, models):
    for values in row["measurements"]:
        enriched = list(features(values))
        yield [[m.score(x) for x in enriched] for m in models]


def select_groups(row, ratings, point):
    groups = timing.filter_groups(row, ratings, *point)
    for g in groups:
        if g["readers"] != "yz":
            raise ValueError("Incorrect pair")
        # The earlier physical splitter writes its default pair to each key.
        g["witnesses"] = ["yz"] * len(g["keys"])
    return groups


def retained(row, pair):
    models, point = pair
    ratings = list(scores(row, models))
    groups = select_groups(row, ratings, point)
    strengths = [[[round(p, 7) for p in seq] for seq in pair] for pair in ratings]
    return dict(id=row["id"], agreed=groups, scores=strengths)


def eligible(counts, dev=False):
    k = counts["keyed"]
    weak = counts["weak"]
    return bool(
        k["accepted"]
        and k["gaps"]
        and k["verified"] >= (0.998 if dev else 0.996) * k["accepted"]
        and k["wrong_gap"] <= (0.0025 if dev else 0.005) * k["gaps"]
        and not k["unread_between"]
        and not counts["negative"]["detected"]
        and (dev or weak["verified"] >= 0.99 * weak["accepted"])
    )


def rank(counts):
    return timing.rank(counts) + 10 * counts["very-weak"]["verified"]


def choose(grid):
    choices = [i for i in range(len(grid)) if eligible(grid[i], True)]
    return max(choices, key=lambda i: rank(grid[i])) if choices else None


def minimum(v):
    return defaultdict(Counter, {name: Counter(r) for name, r in v.items()})


def points():
    return [list(p) for p in POINTS]


def develop(work):
    root = work / TRAIN
    weights = load_json(MODEL)
    for label in ("marks", "gaps"):
        if weights[label]["validation_first"] != DEV:
            raise ValueError("Fitted past reserved controls")
        check(root / (label + ".jsonl.gz"), weights[label]["measurements"][1])
    models = load_models(weights)
    grid = [defaultdict(Counter) for _ in POINTS]
    for t, row in records(work):
        if t["seed"] < DEV:
            continue
        ratings = list(scores(row, models))
        for index, point in enumerate(POINTS):
            groups = select_groups(row, ratings, point)
            counts = compare([g["keys"] for g in groups], t["keys"])
            for key in strata(t):
                grid[index][key].update(counts)
    if any(r["total"]["windows"] != N or r["negative"]["windows"] != 225 for r in grid):
        raise ValueError("Incomplete calibration")
    choice = choose(grid)
    result = dict(
        freeze=load_json(root / "quiet-proposals.json"),
        first_seed=DEV,
        measurements=grid,
        points=points(),
        veto=digest(MODEL),
        choice=choice,
    )
    sealed(DEVELOPMENT, result)
    for p, v in zip(POINTS, grid, strict=True):
        k = v["keyed"]
        print(
            p,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            v["negative"]["detected"],
            v["weak"]["verified"],
            v["very-weak"]["verified"],
            eligible(v, True),
        )
    print("choice", choice, flush=True)


def settings():
    result = load_json(DEVELOPMENT)
    index = result["choice"]
    if (
        result["veto"] != digest(MODEL)
        or index is None
        or result["points"] != points()
        or result["first_seed"] != DEV
        or result["freeze"]["methods"] != methods()
        or choose([minimum(v) for v in result["measurements"]]) != index
    ):
        raise ValueError("Changed or rejected development selection")
    return dict(
        veto=digest(MODEL),
        development=digest(DEVELOPMENT),
        first_seed=TEST,
        point=list(POINTS[index]),
        methods=methods(),
    )


def confirm(work, workers):
    spec = settings()
    truth, passes, frozen = challenge(work, FINAL)
    root = work / FINAL
    model = load_models(load_json(MODEL)), spec["point"]
    jobs = ((root / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth)
    path = root / "quiet-evidence.jsonl.gz"
    counts = defaultdict(lambda: defaultdict(Counter))
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        rows = pool.map(trial, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Wrong challenge order")
            kept = retained(row, model)
            stages = dict(proposed=row, retained=kept)
            groups = {s: x["agreed"] for s, x in stages.items()}
            for stage, witnesses in groups.items():
                stats = compare([g["keys"] for g in witnesses], t["keys"])
                for tag in strata(t):
                    counts[stage][tag].update(stats)
            stats = breakdown(*(p[t["id"]] for p in passes), t["keys"], groups)
            for tag in strata(t):
                counts["coverage"][tag].update(stats)
            write_line(f, stages)
            if i % 500 == 0:
                print(i, flush=True)
    if any(v["total"]["windows"] != 2 * N or v["negative"]["windows"] != 450 for v in counts.values()):
        raise ValueError("Incomplete check")
    ok = eligible(counts["retained"])
    sealed(CONFIRM, dict(**spec, freeze=frozen, measurements=counts, passed=ok, ledger=digest(path)))
    for name in ("proposed", "retained"):
        v = counts[name]
        k = v["keyed"]
        print(
            name,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            k["unread_between"],
            v["negative"]["detected"],
            v["weak"]["verified"],
            v["weak"]["accepted"],
            v["very-weak"]["verified"],
        )
    print("passed", ok)


def verified_model():
    result = load_json(CONFIRM)
    counts = minimum(result["measurements"]["retained"])
    if (
        any(result[k] != v for k, v in settings().items())
        or not result["passed"]
        or counts["total"]["windows"] != 2 * N
        or counts["negative"]["windows"] != 450
        or not eligible(counts)
        or result["freeze"]["controls"] != PACKS[FINAL][2]
    ):
        raise ValueError("Unconfirmed weak-reader model")
    return load_models(load_json(MODEL)), result["point"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "dev", "confirm"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.work, args.workers)
    elif args.action == "fit":
        fit(args.work)
    elif args.action == "dev":
        develop(args.work)
    else:
        confirm(args.work, args.workers)
