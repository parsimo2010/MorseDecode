"""Disjoint control, calibration and confirmation for ten independent acoustic readings."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .adjudicate import check_copy
from .coverage import compressed, read_line, write_line
from .evidence_package import check, write_part
from .joint_features import READERS, assess, context, shape, text
from .pair_reads import inputs, read_pack, verify
from .publish import TAG
from .quiet_review import N, minimum, sealed
from .read_audit import compare, strata
from .resolve import consecutive, load_json, split_gaps
from .survey import ROOT, digest
from .timing_extension import methods as original
from .timing_review import load_models

TRAIN = "reader-joint-more"
FINAL = "reader-joint"
DEV = 1467715 + 6 * N
CHALLENGES = {
    TRAIN: (1467715, 8 * N, "3292c2b24641ad7cd1c089647acf7b9c25f9253339523c42cdcb5fd7f5ff20f7"),
    FINAL: (1499631, 5 * N, "3865eb325b9493d8720e254ac148262e0e9237db4f1f88a6355216dd259c69ac"),
}
MODEL = ROOT / "joint-veto.json"
DEVELOPMENT = ROOT / "joint-development.json"
CHECK = ROOT / "joint-check.json"
POINTS = [
    [w, k, g]
    for w in (4, 3)
    for k, g in (
        (0.999, 0.998),
        (0.998, 0.996),
        (0.995, 0.993),
        (0.992, 0.990),
        (0.988, 0.985),
        (0.980, 0.980),
        (0.970, 0.970),
        (0.950, 0.960),
        (0.925, 0.950),
    )
]


def methods():
    deps = (
        "joint_review",
        "joint_features",
        "quiet_review",
        "quiet_features",
        "reader_controls",
        "independent_copy",
        "carrier_tracking",
        "tracked_methods",
    )
    return (
        original()
        | {s: digest(ROOT / (s + ".py")) for s in deps}
        | {"registration": digest(ROOT / "joint-study.md")}
    )


def freeze(work, name):
    """Seal all ten passes before reading any labels and check exact coverage."""
    seed, count, control = CHALLENGES[name]
    base = work / name
    seen = None
    copies = []
    for path in inputs(work, name, READERS):
        entries = {}
        for raw, _ in read_pack(path):
            verify(raw, 40)
            if raw["id"] in entries:
                raise ValueError("Repeated control")
            entries[raw["id"]] = raw
        if len(entries) != count or seen is not None and seen != entries.keys():
            raise ValueError("Changed control coverage")
        seen = entries.keys()
        copies.append(entries)
    hashes = [digest(f) for f in inputs(work, name, READERS)]
    if len(set(hashes)) != len(READERS):
        raise ValueError("Duplicate reader")
    lock = dict(passes=hashes, readers=READERS, controls=control, first=seed, count=count)
    sealed(base / "joint-freeze.json", lock)
    check(base / "truth.jsonl", control)
    truth = list(map(json.loads, (base / "truth.jsonl").read_bytes().splitlines()))
    if [t["seed"] for t in truth] != list(range(seed, seed + count)) or {t["id"] for t in truth} != seen:
        raise ValueError("Changed challenge order or identity")
    return truth, copies, lock


def ratings(row, classifiers):
    for features in row["measurements"]:
        enriched = list(context(features))
        yield [[clf.score(x) for x in enriched] for clf in classifiers]


def screen(group, scores, setting):
    witnesses, threshold, gap_limit = setting
    keys = group["keys"]
    scores, gaps = scores
    if len(keys) != len(scores) or len(keys) != len(gaps):
        raise ValueError("Missing vote")
    interrupts = {i for i, p in enumerate(gaps) if p < gap_limit}
    valid = [
        i
        for i, (k, p) in enumerate(zip(keys, scores, strict=True))
        if len(k["positions"]) >= witnesses and len(k["certain"]) >= witnesses - 1 and p >= threshold
    ]
    for run in consecutive(valid):
        for indices in split_gaps(run, interrupts):
            ks = [keys[j] for j in indices]
            if not shape(ks):
                continue
            if len(indices) == 2 and (
                min(scores[j] for j in indices) < 0.987
                or min(gaps[j] for j in indices[:-1]) < 0.985
                or group["stats"]["carrier_peak_db"] < 7
            ):
                continue
            yield dict(
                group,
                keys=ks,
                text=text(ks),
                witnesses=[group["witnesses"][j] for j in indices],
                confidence=[round(scores[j], 7) for j in indices],
                gap_confidence=[round(gaps[j], 7) for j in indices[:-1]],
                unfiltered_group=group["proposal"],
            )


def select(row, values, point):
    return [g for p, scores in zip(row["agreed"], values, strict=True) for g in screen(p, scores, point)]


def retained(row, model):
    rules, point = model
    values = list(ratings(row, rules))
    scores = [[[round(p, 7) for p in seq] for seq in pair] for pair in values]
    return dict(id=row["id"], agreed=select(row, values, point), scores=scores)


def update(counts, truth, groups):
    v = compare([g["keys"] for g in groups], truth["keys"])
    for key in strata(truth):
        counts[key].update(v)


def acceptable(counts, dev):
    source = minimum(counts)
    k = source["keyed"]
    w = source["weak"]
    return bool(
        source["total"]["windows"] == (2 if dev else 5) * N
        and source["negative"]["windows"] == (2 if dev else 5) * 225
        and not source["negative"]["detected"]
        and k["accepted"] > 0
        and k["gaps"] > 0
        and not k["unread_between"]
        and k["verified"] >= (0.998 if dev else 0.996) * k["accepted"]
        and k["wrong_gap"] <= (0.0025 if dev else 0.005) * k["gaps"]
        and w["verified"] >= (1 if dev else 100)
        and w["verified"] >= (0.995 if dev else 0.99) * w["accepted"]
    )


def choose(grid):
    def rank(i):
        data = minimum(grid[i])
        return (
            *(data[k]["verified"] for k in ("very-weak", "weak", "timing:erratic", "keyed")),
            POINTS[i][0],
            POINTS[i][1],
            POINTS[i][2],
        )

    if len(grid) != len(POINTS):
        raise ValueError("Wrong threshold grid")
    return max((i for i, e in enumerate(grid) if acceptable(e, True)), key=rank, default=None)


def settings():
    dev = load_json(DEVELOPMENT)
    i = dev["choice"]
    if (
        dev["methods"] != methods()
        or dev["points"] != POINTS
        or dev["first_seed"] != DEV
        or dev["veto"] != digest(MODEL)
        or dev["freeze"]["controls"] != CHALLENGES[TRAIN][2]
        or i is None
        or i != choose(dev["measurements"])
    ):
        raise ValueError("No frozen eligible setting")
    return dict(
        point=POINTS[i],
        development=digest(DEVELOPMENT),
        methods=methods(),
        veto=digest(MODEL),
    )


def approved():
    check_file = load_json(CHECK)
    if (
        any(check_file[k] != v for k, v in settings().items())
        or check_file["freeze"]["controls"] != CHALLENGES[FINAL][2]
        or not check_file["passed"]
        or not acceptable(check_file["measurements"]["retained"], False)
    ):
        raise ValueError("No independent confirmation")
    return load_models(load_json(MODEL)), check_file["point"]


def process(work, workers, confirm=False):
    if confirm:
        spec = settings()
        model = load_models(load_json(MODEL)), spec["point"]
    name = FINAL if confirm else TRAIN
    base = work / name
    truth, copies, lock = freeze(work, name)
    path = base / "joint-judgments.jsonl.gz"
    jobs = ((base / "audio" / (t["id"] + ".wav"), 40, [c[t["id"]] for c in copies]) for t in truth)
    counts = defaultdict(lambda: defaultdict(Counter))
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        for i, (t, row) in enumerate(
            zip(truth, pool.map(assess, jobs, chunksize=4, buffersize=20), strict=True), 1
        ):
            if row["id"] != t["id"]:
                raise ValueError("Misaligned group")
            if confirm:
                stages = dict(proposed=row, retained=retained(row, model))
                for stage, v in stages.items():
                    update(counts[stage], t, v["agreed"])
                write_line(f, stages)
            else:
                write_line(f, row)
            if i % 500 == 0:
                print(i, flush=True)
    if confirm:
        result = acceptable(counts["retained"], False)
        sealed(CHECK, dict(**spec, freeze=lock, ledger=digest(path), measurements=counts, passed=result))
        print(counts["retained"]["keyed"], result, flush=True)
    else:
        sealed(base / "joint-proposals.json", dict(methods=methods(), freeze=lock, ledger=digest(path)))


def examples(work):
    base = work / TRAIN
    report = load_json(base / "joint-proposals.json")
    if report["methods"] != methods() or report["freeze"]["readers"] != READERS:
        raise ValueError("Changed observations")
    for path, code in zip(inputs(work, TRAIN, READERS), report["freeze"]["passes"], strict=True):
        check(path, code)
    check(base / "truth.jsonl", CHALLENGES[TRAIN][2])
    ledger = base / "joint-judgments.jsonl.gz"
    check(ledger, report["ledger"])
    with (base / "truth.jsonl").open("rb") as f:
        for t, row in zip(map(json.loads, f), read_line(ledger), strict=True):
            if row["id"] != t["id"]:
                raise ValueError("Truth mismatch")
            yield t, row


def labels(group, values, truth):
    keys = group["keys"]
    marks, gaps = [], []
    for i, (key, x) in enumerate(zip(keys, context(values), strict=True)):
        good = check_copy([key], truth)[0]["verified"] == 1
        marks.append(dict(x=x, ok=int(good)))
        if i + 1 < len(keys):
            pair = check_copy(keys[i : i + 2], truth)[0]
            if pair["verified"] == 2:
                gaps.append(dict(x=x, ok=int(pair["gaps"] == 1 and not pair["wrong_gap"])))
    return marks, gaps


def fit(work):
    from .corroboration import fit as train

    base = work / TRAIN
    with compressed(base / "empty.jsonl.gz"):
        pass
    with compressed(base / "marks.jsonl.gz") as m, compressed(base / "gaps.jsonl.gz") as g:
        for t, row in examples(work):
            if t["seed"] >= DEV:
                break
            for group, v in zip(row["agreed"], row["measurements"], strict=True):
                for f, items in zip((m, g), labels(group, v, t["keys"]), strict=True):
                    write_line(f, dict(id=t["id"], seed=t["seed"], keys=items))
    data = {}
    for key in ("marks", "gaps"):
        path = base / (key + ".json")
        train(base / "empty.jsonl.gz", base / (key + ".jsonl.gz"), path, validation_first=DEV)
        data[key] = load_json(path)
        print(key, data[key]["positives"], data[key]["samples"])
    sealed(MODEL, data)


def develop(work):
    weights = load_json(MODEL)
    base = work / TRAIN
    for name, w in weights.items():
        if w["validation_first"] != DEV:
            raise ValueError("Fitted on the wrong cycles")
        check(base / (name + ".jsonl.gz"), w["measurements"][1])
    classifiers = load_models(weights)
    grid = [defaultdict(Counter) for p in POINTS]
    for t, row in examples(work):
        if t["seed"] >= DEV:
            scores = list(ratings(row, classifiers))
            for counts, setting in zip(grid, POINTS, strict=True):
                update(counts, t, select(row, scores, setting))
    choice = choose(grid)
    report = load_json(base / "joint-proposals.json")
    sealed(
        DEVELOPMENT,
        dict(
            **report, first_seed=DEV, points=POINTS, veto=digest(MODEL), choice=choice, measurements=grid
        ),
    )
    for counts, point in zip(grid, POINTS, strict=True):
        print(
            point,
            counts["keyed"]["verified"],
            counts["weak"]["verified"],
            counts["very-weak"]["verified"],
            acceptable(counts, True),
        )
    print("choice", choice)


def archive(work, assets):
    spec = settings()
    final = load_json(CHECK)
    if (
        any(final[k] != v for k, v in spec.items())
        or acceptable(final["measurements"]["retained"], False) != final["passed"]
    ):
        raise ValueError("Changed outcome")
    sources = {}
    for name, item in ((TRAIN, load_json(DEVELOPMENT)), (FINAL, final)):
        base = work / name
        truth = base / "truth.jsonl"
        ledger = base / "joint-judgments.jsonl.gz"
        lock = base / "joint-freeze.json"
        check(truth, CHALLENGES[name][2])
        check(ledger, item["ledger"])
        if item["freeze"] != load_json(lock):
            raise ValueError("Broken control seal")
        files = [truth, ledger, lock]
        for f, code in zip(inputs(work, name, READERS), item["freeze"]["passes"], strict=True):
            check(f, code)
            files.append(f)
        if name == TRAIN:
            files.append(base / "joint-proposals.json")
            for k, fitted in load_json(MODEL).items():
                path = base / (k + ".jsonl.gz")
                check(path, fitted["measurements"][1])
                files.append(path)
        sources.update({p.relative_to(work).as_posix(): p for p in files})
    part = write_part(assets / "review-cw-joint-calibration.zip", sources)
    sealed(ROOT / "readers-joint.json", dict(tag=TAG, parts=[part]))
    print(part["asset"], part["size"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prepare", "fit", "dev", "confirm", "archive"))
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--assets", type=Path)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    if args.mode == "fit":
        fit(args.work)
    elif args.mode == "dev":
        develop(args.work)
    elif args.mode == "archive":
        archive(args.work, args.assets)
    else:
        process(args.work, args.workers, args.mode == "confirm")
