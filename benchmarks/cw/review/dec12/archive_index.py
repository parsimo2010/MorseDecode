"""Index a completed find-cw survey by PCM, retaining alias locations and split boundaries."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .coverage import read_line
from .survey import digest


def index(folder):
    if not (folder / "blind/ready").exists():
        raise ValueError("Finder has not marked this survey complete")
    report = json.loads((folder / "coverage.json").read_bytes())
    if (
        digest(folder / "captures.json") != report["source_lock"]
        or digest(folder / "survey.jsonl.gz") != report["survey_sha256"]
    ):
        raise ValueError("Survey no longer matches the coverage record")
    sources = {r["sha256"]: r for r in json.loads((folder / "captures.json").read_bytes())}
    partial = folder / "index.partial"
    total = 0
    with closing(sqlite3.connect(partial)) as db:
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA cache_size=-160000")
        db.execute("DROP TABLE IF EXISTS channels")
        db.execute("""CREATE TABLE channels(
                    id text, source text, split text, first integer, stop integer,
                    lo integer, hi integer, n integer, k integer, gain real, width integer,
                    peak real, stream integer, center integer, search text)""")
        for row in read_line(folder / "survey.jsonl.gz"):
            src = sources[row["sha256"]]
            begin, end = row["bounds"]
            lo, hi = row["tile"]
            if row["file"] != src["file"] or not (0 <= begin <= lo < hi <= end):
                raise ValueError("Unexpected source time")
            if not any(
                group == row["split"]
                and a * 48000 <= begin * src["rate"]
                and end * src["rate"] < b * 48000 + src["rate"]
                for a, b, group in src["partition"]
            ):
                raise ValueError("Partition crossed")
            db.executemany(
                "INSERT INTO channels VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        c["id"],
                        src["sha256"],
                        row["split"],
                        begin,
                        end,
                        lo,
                        hi,
                        row["n"],
                        c["k"],
                        c["gain"],
                        c["width"],
                        c["peak"],
                        row["stream"],
                        row["center"],
                        c["search"],
                    )
                    for c in row["channels"]
                ],
            )
            total += len(row["channels"])
        if total != report["total"]["channels"]:
            raise ValueError("Mismatched channel count")
        db.execute("CREATE INDEX ids ON channels(id)")
        db.execute("CREATE INDEX timeline ON channels(source,first)")
        count = 0
        sha = hashlib.sha256()
        for (key,) in db.execute("SELECT DISTINCT id FROM channels ORDER BY id"):
            sha.update(key.encode())
            count += 1
        if sha.hexdigest() != report["sorted_ids_sha256"] or count != report["unique_wavs"]:
            raise ValueError("Mismatched blind IDs")
        db.commit()
    partial.replace(folder / "index.sqlite3")
    print(folder.name, total, count, "aliases", total - count, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    index(parser.parse_args().folder)
