"""Check the compact distribution. Add --full to read and hash all payloads."""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(file):
    with file.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def audit(path, full=False):
    root = path.resolve()

    def read(n):
        return json.loads((root / "manifests" / (n + ".json")).read_bytes())

    cov = read("coverage")
    reg = read("recordings")
    records = reg["recordings"]
    sources = {r["source_id"]: r for r in records}
    need(len(records) == len(sources) == 59, "Bad source count")
    need(
        Counter(r["rights"] for r in records)
        == {"owner-authorized": 54, "CC-BY-4.0": 1, "CC0-1.0": 4},
        "Invalid permissions",
    )
    expected = {}
    for r in records + reg["derived"]:
        need(
            r["distributed"] if "distributed" in r else r["source_id"] in sources, "Missing source"
        )
        if r.get("group") == "external":
            need(r.get("event") in ("forty", "kc2lrc-20170821"), "Unapproved external")
        offset = 0
        for p in r["parts"]:
            need(
                (root / p["path"]).stat().st_size == p["size"] and p["offset"] == offset, p["path"]
            )
            offset += p["size"]
            expected[p["path"]] = p["sha256"]
        need(offset == r["bytes"], "Master byte count")
    for d in read("downloads"):
        need(d["source_id"] in sources and d["rights"] == "CC0-1.0", d["path"])
        expected[d["path"]] = d["sha256"]
    need(
        {
            p.relative_to(root).as_posix()
            for n in ("downloads", "originals")
            for p in (root / n).rglob("*")
            if p.is_file()
        }
        == set(expected),
        "Extra or missing audio",
    )
    for table, allowed in read("counts_by_source").items():
        counts = Counter()
        per_split = Counter()
        for f in sorted((root / table).glob("*/*.parquet")):
            obj = pq.ParquetFile(f)
            need(("wav_bytes" in obj.schema_arrow.names) == (table == "clips"), str(f))
            for batch in obj.iter_batches(
                columns=["source_id", "recording", "license_id", "split"]
            ):
                # Group the four categorical fields together, without decoding WAVs.
                import pyarrow as pa

                groups = (
                    pa.Table.from_batches([batch])
                    .group_by(["source_id", "recording", "license_id", "split"])
                    .aggregate([([], "count_all")])
                )
                for item in groups.to_pylist():
                    ref = sources[item["source_id"]]
                    need(
                        (ref["file"], ref["rights"]) == (item["recording"], item["license_id"]),
                        str(f),
                    )
                    split = item["split"]
                    need(f.parent.name == ("validation" if split == "valid" else split), str(f))
                    counts[item["source_id"]] += item["count_all"]
                    per_split[f.parent.name] += item["count_all"]
        need(counts == allowed and per_split == cov[table], table)
    db = sqlite3.connect((root / "annotations.sqlite").as_uri() + "?mode=ro", uri=True)
    try:
        for table, n in (
            ("recordings", len(records)),
            ("training", cov["verified"]["train"]),
            ("clips", sum(cov["clips"].values())),
            ("marks", cov["mark_count"]),
        ):
            need(db.execute("SELECT count(*) FROM " + table).fetchone()[0] == n, table)
        need(
            dict(db.execute("SELECT source_id,license_id FROM recordings"))
            == {k: v["rights"] for k, v in sources.items()},
            "Wrong database sources",
        )
        need(
            db.execute("SELECT count(*) FROM clips WHERE verified!=(text IS NOT NULL)").fetchone()
            == (0,),
            "Withheld text",
        )
    finally:
        db.close()
    listed = {line[66:]: line[:64] for line in (root / "SHA256SUMS").read_text().splitlines()}
    actual = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file()
        and p.name != "SHA256SUMS"
        and "__pycache__" not in p.parts
        and ".cache" not in p.parts
        and ".git" not in p.parts
    }
    need(actual == set(listed), f"Unexpected inventory {sorted(actual ^ set(listed))[:4]}")
    for name, code in listed.items():
        if name in expected:
            need(expected[name] == code, name)
        if full or name.startswith(("tools/", "manifests/")) or name.endswith(".md"):
            need(digest(root / name) == code, name)
    print(
        len(records),
        "sources",
        sum(cov["clips"].values()),
        "clips",
        sum(cov["windows"].values()),
        "recipes",
        len(actual),
        "checksummed files",
        sum((root / n).stat().st_size for n in actual) + (root / "SHA256SUMS").stat().st_size,
        "bytes",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--full", action="store_true")
    a = p.parse_args()
    audit(a.root, a.full)
