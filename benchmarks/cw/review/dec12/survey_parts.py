"""Store a large sealed search map as byte-exact chunks, with a checked inverse."""

import argparse
import json
from pathlib import Path

from .publish import write
from .survey import ROOT, digest

LIMIT = 90000000


def split(folder):
    name = folder.name
    src = folder / "survey.jsonl.gz"
    record = json.loads((folder / "coverage.json").read_bytes())
    code = record["survey_sha256"]
    if digest(src) != code:
        raise ValueError("Survey is unlocked")
    dest = ROOT / (name + "-survey.jsonl.gz")
    if src.stat().st_size <= LIMIT:
        dest.write_bytes(src.read_bytes())
        if digest(dest) != code:
            raise ValueError("Bad copy")
        print(dest.name, dest.stat().st_size)
        return
    parts = []
    with src.open("rb") as f:
        while block := f.read(LIMIT):
            p = dest.with_name(dest.name + f".{len(parts) + 1:03d}")
            p.write_bytes(block)
            parts.append(dict(file=p.name, sha256=digest(p), size=len(block)))
    write(ROOT / (name + "-survey-parts.json"), dict(sha256=code, parts=parts))
    print(name, len(parts), src.stat().st_size)


def combine(folder):
    name = folder.name
    dest = folder / "survey.jsonl.gz"
    expected = json.loads((ROOT / (name + "-coverage.json")).read_bytes())["survey_sha256"]
    if dest.exists():
        if digest(dest) != expected:
            raise ValueError("Conflicting destination survey")
        return
    folder.mkdir(exist_ok=True, parents=True)
    temp = folder / "assembling.tmp"
    with temp.open("wb") as f:
        manifest = json.loads((ROOT / (name + "-survey-parts.json")).read_bytes())
        if manifest["sha256"] != expected:
            raise ValueError("Mismatched coverage")
        for i, part in enumerate(manifest["parts"], 1):
            src = ROOT / f"{name}-survey.jsonl.gz.{i:03d}"
            if (
                src.name != part["file"]
                or src.stat().st_size != part["size"]
                or digest(src) != part["sha256"]
            ):
                raise ValueError("Changed part")
            f.write(src.read_bytes())
    if digest(temp) != expected:
        raise ValueError("Combined file altered")
    temp.replace(dest)
    print("Verified", expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("split", "combine"))
    parser.add_argument("folder", type=Path, help="The survey directory, e.g. work/external")
    args = parser.parse_args()
    (split if args.action == "split" else combine)(args.folder)
