"""Freeze both blind passes and join anonymous observations without exposing labels to readers."""

import argparse
import gzip
import hashlib
import json
import sqlite3
import zlib
from collections import Counter
from contextlib import closing
from pathlib import Path

from .survey import ROOT, digest

ARCHIVES = ("legacy", "wide", "public", "external", "noise")
PACKS = (
    ("primary", "deep", "transient", "burst")
    + ARCHIVES
    + tuple(name + "-drift" for name in ("hdsdr",) + ARCHIVES)
)


def read_pack(path):
    with gzip.open(path, "rb") as f:
        for line in f:
            yield json.loads(line), line


def inputs(source, pack, pair="ab"):
    prefix = "" if pack == "primary" else pack + "-"
    return [source / ("reader-" + name) / (prefix + "reads.jsonl.gz") for name in pair]


def verify(row, duration):
    if not isinstance(row["chars"], list) or not isinstance(row["text"], str):
        raise ValueError("Missing literal copy")
    for c in row["chars"]:
        if not set(["ok", "unit", "space", "pattern", "marks", "symbol", "hz"]).issubset(c):
            raise ValueError((row["id"], c))
        if c["ok"] and (not c["marks"] or not c["unit"] or not c["hz"]):
            raise ValueError("Unwitnessed mark")
        if (
            duration
            and c["ok"]
            and not (-0.01 <= c["marks"][0][0] < c["marks"][-1][1] <= duration + 0.01)
        ):
            raise ValueError("Observation outside the review WAV")


def readers(args):
    name = args.name
    folder = args.out if name == "primary" else args.out / name
    pair = getattr(args, "pair", "ab")
    suffix = "" if pair == "ab" else "-" + pair
    refs = inputs(args.out, name, pair)
    paths = [Path(x) for x in args.reads] if args.reads else refs
    report = {"survey": name, "passes": [digest(path) for path in paths]}
    if len(set(report["passes"])) != 2:
        raise ValueError("Matching reader file hashes")
    if suffix:
        report["readers"] = pair
    lock = ROOT / (name + suffix + "-read-lock.json")
    if lock.exists() and json.loads(lock.read_bytes())["passes"] != report["passes"]:
        raise ValueError("Readers differ from prior freeze")
    stats = []
    archive = folder / ("frozen" + suffix + ".sqlite3")
    partial = folder / ("frozen" + suffix + ".partial")
    if archive.exists():
        with closing(sqlite3.connect(archive)) as db:
            recorded = json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])
            if recorded["passes"] != report["passes"]:
                raise ValueError("Changed reader identity")
            lock.write_bytes((json.dumps(recorded, indent=2) + "\n").encode())
            return
    # No comparison is attempted until two complete independent artifacts are present.
    with closing(sqlite3.connect(partial)) as db:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA cache_size=-160000")
        db.execute("DROP TABLE IF EXISTS recordings")
        db.execute("DROP TABLE IF EXISTS metadata")
        db.execute("CREATE TABLE metadata (data text)")
        db.execute("""CREATE TABLE recordings (
                      id text PRIMARY KEY, duration real, synthetic integer,
                      a blob, b blob)""")
        index = folder / "index.sqlite3"
        with closing(sqlite3.connect(f"file:{index.as_posix()}?mode=ro", uri=True)) as mapping:
            durations = {
                i: (b - a) // 6 / 8000
                for i, a, b in mapping.execute("SELECT id, first, stop FROM channels")
            }
            db.executemany(
                "INSERT INTO recordings (id,duration,synthetic) VALUES (?,?,0)", durations.items()
            )
        report["channels"] = len(durations)
        if name in ("primary", "transient"):
            with (folder / "controls.jsonl").open("rb") as f:
                for row in map(json.loads, f):
                    durations[row["id"]] = 40.0
                    db.execute(
                        "INSERT INTO recordings (id,duration,synthetic) VALUES (?,40,1)", (row["id"],)
                    )
            report["controls"] = len(durations) - report["channels"]
            report["controls_sha256"] = digest(folder / "controls.jsonl")
        report["ids_sha256"] = hashlib.sha256("".join(sorted(durations)).encode()).hexdigest()
        for key, path in zip("ab", paths):
            count = Counter()
            for row, raw in read_pack(path):
                ident = row["id"]
                if ident not in durations:
                    raise ValueError("Unexpected anonymous ID " + ident)
                verify(row, durations[ident])
                insert = db.execute(
                    f"UPDATE recordings SET {key}=? WHERE id=? AND {key} IS NULL",
                    (zlib.compress(raw, 1), ident),
                )
                if insert.rowcount != 1:
                    raise ValueError("Duplicate read " + ident)
                count["windows"] += 1
                count["keys"] += len(row["chars"])
                count["credible"] += sum(c["ok"] for c in row["chars"])
                if count["windows"] % 10000 == 0:
                    print(key, dict(count), flush=True)
            if count["windows"] != len(durations):
                raise ValueError(("Missing blind WAVs", path, count["windows"], len(durations)))
            stats.append(dict(count))
        report["observations"] = stats
        if report["passes"] != [digest(path) for path in paths]:
            raise ValueError("Incomplete write during freeze")
        db.execute("INSERT INTO metadata VALUES (?)", (json.dumps(report),))
        db.commit()
    partial.replace(archive)
    lock.write_bytes((json.dumps(report, indent=2) + "\n").encode())
    print(report, flush=True)


def lookup(db, ident):
    duration, a, b = db.execute("SELECT duration,a,b FROM recordings WHERE id=?", (ident,)).fetchone()
    return duration, json.loads(zlib.decompress(a)), json.loads(zlib.decompress(b))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", choices=PACKS, required=True)
    p.add_argument("--pair", choices=("ab", "cd", "gh", "op"), default="ab")
    p.add_argument("--reads", nargs=2, type=Path)
    readers(p.parse_args())


if __name__ == "__main__":
    main()
