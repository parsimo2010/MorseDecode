"""Seal weak-signal reader code, anonymous copies and calibration measurements."""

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


def prepare(work, assets):
    result = load_json(ROOT / "faint-check.json")
    sources = {}
    for path, expected in METHODS.items():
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
    for name, stamp in zip("gh", result["freeze"]["passes"], strict=True):
        p = work / ("reader-" + name) / "reader-new-reads.jsonl.gz"
        check(p, stamp)
        check(work / ("recheck2-" + name + ".jsonl.gz"), stamp)
        tests[p.relative_to(work).as_posix()] = p
    controls = work / "reader-new"
    check(controls / "truth.jsonl", result["freeze"]["controls"])
    check(controls / "faint-train.jsonl.gz", result["training"])
    check(controls / "faint-proposals.json", result["proposals"])
    check(controls / "faint-proposals.jsonl.gz", load_json(controls / "faint-proposals.json")["ledger"])
    check(ROOT / "faint-veto.json", result["veto"])
    check(ROOT / "faint_review.py", result["review"])
    for f in sorted(controls.glob("faint-*")):
        if f.is_file() and f.name != "faint-empty.jsonl.gz":
            tests[f.relative_to(work).as_posix()] = f
    for k in [
        "reader-g/evaluation.json",
        "reader-g/synthetic-report.md",
        "reader-h/synthetic-results.json",
        "reader-h/synthetic-results.md",
    ]:
        sources[k] = work / k
    parts = [
        write_part(assets / "review-cw-readers-gh.zip", sources),
        write_part(assets / "review-cw-gh-calibration.zip", tests),
    ]
    write(ROOT / "readers-gh.json", dict(tag=TAG, parts=parts))
    print([(x["asset"], x["size"]) for x in parts])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("assets", type=Path)
    a = p.parse_args()
    prepare(a.work, a.assets)
