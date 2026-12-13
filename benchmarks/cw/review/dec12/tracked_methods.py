"""Install small independent wrappers for two frozen, separately compiled readers."""

import argparse
from pathlib import Path

from .evidence_package import check
from .publish import write
from .resolve import load_json
from .survey import ROOT, digest

PAIR = {"r": "m", "s": "n"}


def wrapper(side):
    base = PAIR[side]
    return f'''"""Isolated frequency tracking for the frozen reader {base.upper()}."""

from pathlib import Path
from benchmarks.cw.review.dec12.carrier_tracking import load_reader, read

SIDE = "{side}"
SOURCE = Path(__file__).resolve().parents[2] / "reader-{base}" / "frozen"
READER = load_reader(SIDE, SOURCE)


def record(path):
    return read(READER, SIDE, path)
'''


def prepare(work, seal=False):
    source = load_json(ROOT / "integrated-methods.json")
    records = {}
    for side, parent in PAIR.items():
        base = work / ("reader-" + parent)
        frozen = base / "frozen"
        original = source[parent]
        check(base / original["name"], original["method"])
        import zipfile

        with zipfile.ZipFile(base / original["name"]) as z:
            for member in z.namelist():
                if not member.endswith("/") and z.read(member) != (frozen / member).read_bytes():
                    raise ValueError("Changed base reader " + member)
        folder = work / ("reader-" + side)
        path = folder / "frozen" / "reader.py"
        code = wrapper(side).encode()
        if not path.exists() and not seal:
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(code)
        if path.read_bytes() != code:
            raise ValueError("Changed tracking preprocessor")
        records[side] = dict(
            parent=parent,
            source=original["method"],
            tracking=digest(ROOT / "carrier_tracking.py"),
            wrapper=digest(path),
            factory=digest(Path(__file__)),
        )
        if seal:
            records[side]["ledger"] = digest(folder / "reader-tracked-reads.jsonl.gz")
    if seal:
        f = ROOT / "tracked-methods.json"
        if f.exists() and load_json(f) != records:
            raise ValueError("Original seal differs")
        write(f, records)
    print(records, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--seal", action="store_true")
    a = parser.parse_args()
    prepare(a.work, a.seal)
