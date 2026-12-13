"""Second confirmation of the two independent retuned readers on new audio."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import quiet_review as base
from .coverage import compressed, write_line
from .evidence_package import check, write_part
from .pair_reads import inputs, read_pack, verify
from .publish import TAG
from .quiet_evidence import trial_files
from .quiet_retest import truncate
from .read_audit import compare, strata
from .reading_ceiling import breakdown, validated_copies
from .resolve import load_json
from .survey import ROOT, digest
from .timing_review import load_models
from .tracked_methods import prepare
from .tracked_review import STUDY, benefit, trial

FIRST = 1345907
COUNT = 4 * base.N
CONTROL = "56d0942fbdf25a909ad80af2218c8bb70cf91ecd2e115830cf6f38f0546066a4"
NAME = "reader-tracked-retest"
CHECK = ROOT / "tracked-repeat-check.json"


def lock():
    failed = load_json(STUDY.confirmation)
    first = base.settings(STUDY)
    if (
        any(failed[k] != v for k, v in first.items())
        or failed["passed"]
        or failed["measurements"]["retained"]["keyed"]["unread_between"] != 1
    ):
        raise ValueError("Unregistered original result")
    return dict(
        registration=digest(ROOT / "tracked-retest.md"),
        method=digest(Path(__file__)),
        tracking=digest(ROOT / "tracked_review.py"),
        interruptions=digest(ROOT / "quiet_retest.py"),
        previous=digest(STUDY.confirmation),
        source=digest(ROOT / "tracked-methods.json"),
        veto=first["veto"],
        point=[0.992, 0.990],
        first_seed=FIRST,
        controls=CONTROL,
        expected=COUNT,
    )


def retained(row, model):
    classifiers, point = model
    rated = [
        (key, truncate(group["keys"], gap))
        for group, (key, gap) in zip(row["agreed"], base.scores(row, classifiers), strict=True)
    ]
    kept = base.select_groups(STUDY, row, rated, point)
    scores = [[[round(p, 7) for p in values] for values in pair] for pair in rated]
    return dict(id=row["id"], agreed=kept, scores=scores)


def eligible(stats):
    counts = base.minimum(stats["retained"])
    return bool(
        set(stats) == {"coverage", "proposed", "retained"}
        and all(
            s["total"]["windows"] == COUNT and s["negative"]["windows"] == 900 for s in stats.values()
        )
        and counts["weak"]["accepted"]
        and base.eligible(counts)
        and benefit(counts)
    )


def checked():
    result = load_json(CHECK)
    if (
        any(result[k] != v for k, v in lock().items())
        or not result["passed"]
        or not eligible(result["measurements"])
    ):
        raise ValueError("Tracking repeat requires successful confirmation")
    return load_models(load_json(STUDY.model)), result["point"]


def confirm(work, assets, workers):
    prepare(work, seal=True)
    trial_files(STUDY, work, load_json(ROOT / "tracked-methods.json"))
    spec = lock()
    model = load_models(load_json(STUDY.model)), spec["point"]
    folder = work / NAME
    copies = inputs(work, NAME, STUDY.pair)
    codes = []
    for file in copies:
        ids = set()
        codes.append(digest(file))
        for row, _ in read_pack(file):
            verify(row, 40)
            if row["id"] in ids:
                raise ValueError("Duplicate reading")
            ids.add(row["id"])
        if len(ids) != COUNT:
            raise ValueError("Incomplete pass")
    frozen = dict(passes=codes, controls=CONTROL, first=FIRST, count=COUNT)
    seal = folder / "retest-freeze.json"
    base.sealed(seal, frozen)
    truth, passes = validated_copies(work, NAME, STUDY.pair, frozen)
    if [t["seed"] for t in truth] != list(range(FIRST, FIRST + COUNT)):
        raise ValueError("Wrong controls")
    path = folder / "retest.jsonl.gz"
    jobs = ((folder / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth)
    stats = defaultdict(lambda: defaultdict(Counter))
    with compressed(path) as out, ProcessPoolExecutor(workers) as pool:
        for i, (t, row) in enumerate(
            zip(truth, pool.map(trial, jobs, chunksize=3, buffersize=24), strict=True), 1
        ):
            if row["id"] != t["id"]:
                raise ValueError("Control order changed")
            stages = dict(proposed=row, retained=retained(row, model))
            groups = {s: b["agreed"] for s, b in stages.items()}
            for stage, witnesses in groups.items():
                counts = compare([g["keys"] for g in witnesses], t["keys"])
                for key in strata(t):
                    stats[stage][key].update(counts)
            counts = breakdown(*(p[t["id"]] for p in passes), t["keys"], groups)
            for key in strata(t):
                stats["coverage"][key].update(counts)
            write_line(out, stages)
            if i % 500 == 0:
                print(i, flush=True)
    passed = eligible(stats)
    base.sealed(
        CHECK, dict(**spec, freeze=frozen, ledger=digest(path), measurements=stats, passed=passed)
    )
    check(folder / "truth.jsonl", CONTROL)
    src = copies + [folder / "truth.jsonl", seal, path]
    part = write_part(
        assets / "review-cw-rs-repeat.zip", {p.relative_to(work).as_posix(): p for p in src}
    )
    base.sealed(ROOT / "readers-rs-repeat.json", dict(tag=TAG, parts=[part]))
    print(stats["retained"]["keyed"], "passed", passed, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("assets", type=Path)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    confirm(args.work, args.assets, args.workers)
