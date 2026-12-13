"""Source and blind-control archives for the low-power reader comparison."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from . import quiet_review as study
from .evidence_package import check, write_part
from .publish import TAG, write
from .resolve import load_json
from .survey import ROOT, digest


def method_files(cfg, work, registry):
    sources = {}
    for label in cfg.pair:
        folder = work / ("reader-" + label)
        method = registry[label]
        path = folder / method["name"]
        check(path, method["method"])
        with zipfile.ZipFile(path) as z:
            if (
                z.testzip()
                or "reader.py" not in z.namelist()
                or len(z.namelist()) != len(set(z.namelist()))
            ):
                raise ValueError("Invalid frozen method zip")
            for member in z.namelist():
                item = Path(member)
                if (
                    item.is_absolute()
                    or ".." in item.parts
                    or item.suffix.lower()
                    in (
                        ".dll",
                        ".a",
                        ".so",
                        ".wav",
                        ".gz",
                        ".exe",
                        ".obj",
                        ".lib",
                        ".pdb",
                        ".pyc",
                    )
                ):
                    raise ValueError("Expected reader source only")
                if not member.endswith("/"):
                    check(folder / "frozen" / member, hashlib.sha256(z.read(member)).hexdigest())
        entries = [path]
        if "evaluation" in method:
            for filename, stamp in method["evaluation"].items():
                if Path(filename).name != filename or Path(filename).suffix not in {".md", ".json"}:
                    raise ValueError("Expected evaluation files in the reader directory")
                check(folder / filename, stamp)
                entries.append(folder / filename)
        else:
            entries.extend([folder / "evaluation.md", folder / "evaluation.json"])
        if label == "z":
            entries.append(folder / "RUN.md")
        if label == "y":
            entries.append(folder / "verification.md")
        for f in entries:
            sources[f.relative_to(work).as_posix()] = f
    return sources


def trial_files(cfg, work, registry, *, expected=None):
    dev = load_json(cfg.development)
    test = load_json(cfg.confirmation)
    if expected is None:
        expected = study.settings(cfg)
    if any(test[k] != v for k, v in expected.items()):
        raise ValueError("Unregistered check")
    if bool(test["passed"]) != study.eligible(study.minimum(test["measurements"]["retained"])):
        raise ValueError("Invalid verdict")
    controls = {}
    for name, key in ((cfg.train, dev["freeze"]["freeze"]), (cfg.final, test["freeze"])):
        base = work / name
        if load_json(base / f"{cfg.name}-freeze.json") != key:
            raise ValueError("Changed control lock")
        check(base / "truth.jsonl", key["controls"])
        entries = [base / "truth.jsonl", base / f"{cfg.name}-freeze.json"]
        for label, stamp in zip(cfg.pair, key["passes"], strict=True):
            path = work / ("reader-" + label) / (name + "-reads.jsonl.gz")
            check(path, stamp)
            if name == cfg.final:
                check(path, registry[label]["ledger"])
                compare(work / ("recheck4-" + label + ".jsonl.gz"), path)
            entries.append(path)
        if name == cfg.train:
            if load_json(base / f"{cfg.name}-proposals.json") != dev["freeze"]:
                raise ValueError("Proposal seal changed")
            check(base / f"{cfg.name}-proposals.jsonl.gz", dev["freeze"]["ledger"])
            entries.extend(
                [base / f"{cfg.name}-proposals.json", base / f"{cfg.name}-proposals.jsonl.gz"]
            )
            for label, model in load_json(cfg.model).items():
                path = base / (label + ".jsonl.gz")
                check(path, model["measurements"][1])
                entries.append(path)
        else:
            check(base / f"{cfg.name}-evidence.jsonl.gz", test["ledger"])
            entries.append(base / f"{cfg.name}-evidence.jsonl.gz")
        for f in entries:
            controls[f.relative_to(work).as_posix()] = f
    return controls


def compare(replay, original):
    import gzip

    if digest(replay) == digest(original):
        return
    with gzip.open(replay) as a, gzip.open(original) as b:
        for left, right in zip(a, b, strict=True):
            if json.loads(left) != json.loads(right):
                raise ValueError("Reader failed blind reproduction")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("assets", type=Path)
    p.add_argument("--pair", choices=[*study.STUDIES, "mn"], default="yz")
    a = p.parse_args()
    expected = None
    if a.pair == "mn":
        from .integrated_review import STUDY, settings

        cfg = STUDY
        expected = settings()
    else:
        cfg = study.STUDIES[a.pair]
    registry = load_json(ROOT / f"{cfg.name}-methods.json")
    src = method_files(cfg, a.work, registry)
    controls = trial_files(cfg, a.work, registry, expected=expected)
    parts = [
        write_part(a.assets / f"review-cw-readers-{cfg.pair}.zip", src),
        write_part(a.assets / f"review-cw-{cfg.pair}-calibration.zip", controls),
    ]
    write(ROOT / f"readers-{cfg.pair}.json", dict(tag=TAG, parts=parts))
    print([(p["asset"], p["size"]) for p in parts])


if __name__ == "__main__":
    main()
