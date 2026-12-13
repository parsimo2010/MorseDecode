"""Retuned acoustic measurements on new blind controls.

Use the original low-signal feature extractor. Its two registered pair names
only set metadata, so replace that metadata before group or threshold tests.
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import quiet_review as study
from .coverage import compressed, write_line
from .evidence_package import check, write_part
from .publish import TAG, write
from .quiet_evidence import trial_files
from .read_audit import compare, strata
from .reading_ceiling import breakdown, validated_copies
from .resolve import load_json
from .survey import ROOT, digest
from .tracked_methods import prepare as install

STUDY = study.Study(
    "rs",
    "tracked",
    1236215,
    "ce40af952c0416dc7e2ac67eda90237365ee0abeebc3a2329119a2d110b2f710",
    1284738,
    "5510fee563f42f3f73e14615e0b994965346872740f05f7b3029132c072a3e0b",
)


def review(a, b, duration, path):
    row = study.quiet_features.review(a, b, duration, path)
    for group in row["agreed"]:
        group["readers"] = STUDY.pair
        group["witnesses"] = [STUDY.pair] * len(group["keys"])
    return row


def trial(job):
    path, a, b = job
    return review(a, b, 40, path)


def collect(work, workers, confirm):
    cfg = STUDY
    name = cfg.final if confirm else cfg.train
    base = work / name
    suffix = "evidence" if confirm else "proposals"
    path = base / f"{cfg.name}-{suffix}.jsonl.gz"
    if confirm:
        spec = study.settings(cfg)
        model = study.load_models(load_json(cfg.model)), spec["point"]
        install(work, seal=True)
    truth, passes, frozen = study.challenge(cfg, work, name)
    jobs = ((base / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth)
    counts = defaultdict(lambda: defaultdict(Counter))
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        rows = pool.map(trial, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Changed control order")
            if confirm:
                stages = dict(proposed=row, retained=study.retained(cfg, row, model))
                groups = {s: x["agreed"] for s, x in stages.items()}
                for stage, witnesses in groups.items():
                    stats = compare([g["keys"] for g in witnesses], t["keys"])
                    for tag in strata(t):
                        counts[stage][tag].update(stats)
                stats = breakdown(*(p[t["id"]] for p in passes), t["keys"], groups)
                for tag in strata(t):
                    counts["coverage"][tag].update(stats)
                write_line(f, stages)
            else:
                write_line(f, row)
            if i % 500 == 0:
                print(i, flush=True)
    if not confirm:
        study.sealed(
            base / f"{cfg.name}-proposals.json",
            dict(freeze=frozen, ledger=digest(path), methods=study.methods(cfg)),
        )
        return
    if any(
        v["total"]["windows"] != 2 * study.N or v["negative"]["windows"] != 450 for v in counts.values()
    ):
        raise ValueError("Incomplete challenge")
    ok = study.eligible(counts["retained"])
    study.sealed(
        cfg.confirmation,
        dict(**spec, freeze=frozen, measurements=counts, passed=ok, ledger=digest(path)),
    )
    for name in ("proposed", "retained"):
        print(name, counts[name]["keyed"], counts[name]["very-weak"])
    print("eligible", ok, "practical", benefit(counts["retained"]))


def recall(data):
    return (
        sum(data["speed:" + s].get("verified", 0) / data["speed:" + s]["expected"] for s in ("5", "9"))
        / 2
    )


def benefit(data):
    early = load_json(ROOT / "integrated-check.json")["measurements"]["retained"]
    return bool(data["very-weak"].get("verified") or recall(data) > recall(early))


def field_pair():
    model = study.verified_model(STUDY)
    if not benefit(load_json(STUDY.confirmation)["measurements"]["retained"]):
        raise ValueError("No practical gain on controls")
    return model


def baseline(work):
    cfg = STUDY
    result = load_json(cfg.confirmation)
    if result["freeze"]["controls"] != cfg.test_sha:
        raise ValueError("Changed check")
    frozen = dict(result["freeze"])
    files = [work / ("reader-" + k) / (cfg.final + "-reads.jsonl.gz") for k in "mn"]
    frozen["passes"] = [digest(f) for f in files]
    truth, passes = validated_copies(work, cfg.final, "mn", frozen)
    counts = defaultdict(Counter)
    for t in truth:
        row = breakdown(*(p[t["id"]] for p in passes), t["keys"], {})
        for tag in strata(t):
            counts[tag].update(row)
    study.sealed(cfg.path("untracked.json"), dict(freeze=frozen, coverage=counts))
    for k in ["keyed", "slow", "weak", "very-weak"]:
        print(k, [v[k]["shared_attempt"] for v in [counts, result["measurements"]["coverage"]]])


def publish(work, assets):
    if assets is None:
        raise ValueError("Supply the release directory")
    cfg = STUDY
    install(work, seal=True)
    registry = load_json(cfg.path("methods.json"))
    cold = load_json(cfg.path("untracked.json"))
    files = trial_files(cfg, work, registry)
    for label, sha in zip("mn", cold["freeze"]["passes"], strict=True):
        f = work / ("reader-" + label) / (cfg.final + "-reads.jsonl.gz")
        check(f, sha)
        files[f.relative_to(work).as_posix()] = f
    methods = {}
    for label, info in registry.items():
        f = work / ("reader-" + label) / "frozen/reader.py"
        check(f, info["wrapper"])
        methods[f.relative_to(work).as_posix()] = f
    for src in ("carrier_tracking.py", "tracked_methods.py", "tracked_review.py"):
        methods["benchmarks/cw/review/dec12/" + src] = ROOT / src
    parts = [
        write_part(assets / f"review-cw-readers-{cfg.pair}.zip", methods),
        write_part(assets / f"review-cw-{cfg.pair}-calibration.zip", files),
    ]
    write(ROOT / f"readers-{cfg.pair}.json", dict(tag=TAG, parts=parts))
    print([(p["asset"], p["size"]) for p in parts])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("prepare", "fit", "dev", "confirm", "baseline", "archive"))
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--assets", type=Path)
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    if a.mode in ("prepare", "confirm"):
        collect(a.work, a.workers, a.mode == "confirm")
    elif a.mode == "fit":
        study.fit(STUDY, a.work)
    elif a.mode == "dev":
        study.develop(STUDY, a.work)
    elif a.mode == "baseline":
        baseline(a.work)
    elif a.mode == "archive":
        publish(a.work, a.assets)
