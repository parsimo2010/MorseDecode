"""Seal weak-signal and timing reader code, anonymous copies and calibration measurements."""

import argparse
import hashlib
import zipfile
from pathlib import Path

from .evidence_package import check, write_part
from .publish import TAG, write
from .resolve import load_json
from .survey import ROOT, digest

METHODS = {
    "reader-g/reader-g-source.zip": "5e98b2a9baed268733cbeef5ba1120ebd61e476a90bc23b039b9a8a0c2543a60",
    "reader-h/reader-h-method.zip": "51855b01b484624d91734be0775cdc65d6f52195c9cfef46f7692fc82dfebda7",
}
TIMING_METHODS = {
    "reader-o/reader-o-source.zip": "25769775b39261c94eff9ab076af7ec64e9a6c576c56444692f69b7054315399",
    "reader-p/reader-p-method.zip": "1676e679ec288f74a26db237351df969cca22140cc32fdaba17ceb7bae4e3320",
}


def prepare(work, assets, timing=False):
    stem, letters, pack, run = (
        ("timing", "op", "reader-timing", "recheck3")
        if timing
        else ("faint", "gh", "reader-new", "recheck2")
    )
    result = load_json(ROOT / (stem + "-check.json"))
    sources = {}
    for path, expected in (TIMING_METHODS if timing else METHODS).items():
        src = work / path
        check(src, expected)
        with zipfile.ZipFile(src) as z:
            if z.testzip() or any(
                Path(n).is_absolute()
                or ".." in Path(n).parts
                or Path(n).suffix.lower() in {".wav", ".dll", ".exe", ".gz"}
                for n in z.namelist()
            ):
                raise ValueError("Unsafe source-only release")
            code = [n for n in z.namelist() if Path(n).name == "reader.py"]
            if len(code) != 1 or hashlib.sha256(z.read(code[0])).hexdigest() != digest(
                src.parent / "frozen/reader.py"
            ):
                raise ValueError("The installed code differs from the archive")
        sources[path] = src
    tests = {}
    for name, stamp in zip(letters, result["freeze"]["passes"], strict=True):
        p = work / ("reader-" + name) / (pack + "-reads.jsonl.gz")
        check(p, stamp)
        check(work / (run + "-" + name + ".jsonl.gz"), stamp)
        tests[p.relative_to(work).as_posix()] = p
    controls = work / pack
    check(controls / "truth.jsonl", result["freeze"]["controls"])
    if timing:
        for kind in ("marks", "gaps"):
            check(controls / ("timing-" + kind + ".jsonl.gz"), result["training"][kind])
        for module, value in result["methods"].items():
            check(ROOT / (module + ".py"), value)
    else:
        check(controls / "faint-train.jsonl.gz", result["training"])
    proposals = controls / (stem + "-proposals.json")
    check(proposals, result["proposals"])
    check(proposals.with_suffix(".jsonl.gz"), load_json(proposals)["ledger"])
    check(ROOT / (stem + "-veto.json"), result["veto"])
    check(ROOT / (stem + "_review.py"), result["review"])
    for f in sorted(controls.glob(stem + "-*")):
        if f.is_file() and f.name != stem + "-empty.jsonl.gz":
            tests[f.relative_to(work).as_posix()] = f
    reports = (
        [
            "reader-o/evaluation/evaluation.md",
            "reader-o/evaluation/evaluation.csv.gz",
            "reader-o/evaluation/README.md",
            "reader-p/evaluation.md",
            "reader-p/evaluation.csv",
            "reader-p/duration-study.txt",
        ]
        if timing
        else [
            "reader-g/evaluation.json",
            "reader-g/synthetic-report.md",
            "reader-h/synthetic-results.json",
            "reader-h/synthetic-results.md",
        ]
    )
    for k in reports:
        sources[k] = work / k
    parts = [
        write_part(assets / ("review-cw-readers-" + letters + ".zip"), sources),
        write_part(assets / ("review-cw-" + letters + "-calibration.zip"), tests),
    ]
    write(ROOT / ("readers-" + letters + ".json"), dict(tag=TAG, parts=parts))
    print([(x["asset"], x["size"]) for x in parts])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("assets", type=Path)
    p.add_argument("--timing", action="store_true")
    a = p.parse_args()
    prepare(a.work, a.assets, a.timing)
