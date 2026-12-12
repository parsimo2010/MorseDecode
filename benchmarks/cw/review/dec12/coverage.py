"""Freeze the complete survey, validate tile and partition coverage, and index anonymous WAVs."""

import argparse
import gzip
import hashlib
import json
import sqlite3
import wave
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path

from .survey import REGISTRY, ROOT, digest, jobs


@contextmanager
def compressed(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    with (
        tmp.open("wb") as handle,
        gzip.GzipFile("", "wb", compresslevel=6, fileobj=handle, mtime=0) as file,
    ):
        yield file
    tmp.replace(path)


def write_line(file, value):
    file.write((json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n").encode())


def read_line(path):
    with gzip.open(path, "rb") as source:
        yield from map(json.loads, source)


def build(work, name, verify_pcm=False):
    source = work if name == "primary" else work / name
    if not (source / "blind/ready").is_file():
        raise ValueError("Survey not finished")
    rows = json.loads(REGISTRY.read_bytes())
    database = source / "index.sqlite3"
    packed = ROOT / (name + "-survey.jsonl.gz")
    counts = {}
    with closing(sqlite3.connect(database)) as db, compressed(packed) as archive:
        db.execute("DROP TABLE IF EXISTS channels")
        db.execute("""CREATE TABLE channels(
                   id text primary key, source text, split text, first integer, stop integer,
                   lo integer, hi integer, n integer, k integer, gain real, width integer,
                   peak real)""")
        for _, _, src, split, lo, hi, begin, end in jobs(None, None, rows):
            key = f"{src['sha256'][:12]}_{lo:010}.json"
            row = json.loads((source / "tiles" / key).read_bytes())
            if (
                row["bounds"] != [begin, end]
                or row["tile"] != [lo, hi]
                or row["split"] != split
                or row["sha256"] != src["sha256"]
                or row["file"] != src["file"]
            ):
                raise ValueError("Unexpected coverage at " + key)
            stats = counts.setdefault(src["file"], Counter())
            stats.update(
                dict(
                    frames=hi - lo,
                    tiles=1,
                    peaks=len(row["peaks"]),
                    channels=len(row["channels"]),
                    review_samples=len(row["channels"]) * ((end - begin) // 6),
                )
            )
            for channel in row["channels"]:
                if channel["pitch"] != 700:
                    raise ValueError("Unexpected review pitch")
                ident = channel["id"]
                db.execute(
                    "INSERT INTO channels VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        ident,
                        src["sha256"],
                        split,
                        begin,
                        end,
                        lo,
                        hi,
                        row["n"],
                        channel["k"],
                        channel["gain"],
                        channel["width"],
                        channel["peak"],
                    ),
                )
                if verify_pcm:
                    with wave.open(str(source / "blind/audio" / (ident + ".wav")), "rb") as f:
                        if (f.getframerate(), f.getsampwidth(), f.getnchannels(), f.getnframes()) != (
                            8000,
                            2,
                            1,
                            (end - begin) // 6,
                        ):
                            raise ValueError(ident)
                        if (
                            hashlib.sha256(b"8000/2/" + f.readframes(f.getnframes())).hexdigest()
                            != ident
                        ):
                            raise ValueError("Changed review WAV " + ident)
            write_line(archive, row)
        for src in rows:
            if counts[src["file"]]["frames"] != src["frames"]:
                raise ValueError("Survey does not cover original")
        db.execute("CREATE INDEX timeline ON channels(source, first)")
        db.commit()
        expected = {r[0] for r in db.execute("SELECT id FROM channels")}
        if name in ("primary", "transient"):
            with (source / "controls.jsonl").open("rb") as file:
                for control in map(json.loads, file):
                    ident = control["id"]
                    if ident in expected:
                        raise ValueError("Repeated control")
                    expected.add(ident)
        actual = {p.stem for p in (source / "blind/audio").glob("*.wav")}
        if expected != actual:
            raise ValueError(f"Missing {len(expected - actual)}, extra {len(actual - expected)}")
    total = sum(counts.values(), Counter())
    data = dict(registry=digest(REGISTRY), survey=digest(packed), counts=counts, total=total)
    (ROOT / (name + "-coverage.json")).write_bytes((json.dumps(data, indent=2) + "\n").encode())
    print(name, total, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--name", choices=["primary", "deep", "transient", "burst"], required=True)
    parser.add_argument("--verify-pcm", action="store_true")
    args = parser.parse_args()
    build(args.out, args.name, args.verify_pcm)


if __name__ == "__main__":
    main()
