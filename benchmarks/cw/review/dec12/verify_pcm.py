"""Check every anonymous waveform against the frozen survey, including untranscribed windows."""

import argparse
import hashlib
import json
import sqlite3
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from .pair_reads import PACKS
from .survey import ROOT, digest


def check(path, key, size):
    with wave.open(str(path), "rb") as f:
        if (f.getframerate(), f.getsampwidth(), f.getnchannels(), f.getnframes()) != (8000, 2, 1, size):
            raise ValueError("Wrong format or length " + key)
        sha = hashlib.sha256(b"8000/2/")
        data = f.readframes(size)
        if len(data) != size * 2:
            raise ValueError("Truncated " + key)
        sha.update(data)
        if sha.hexdigest() != key:
            raise ValueError("Changed review audio " + key)
    return size


def batch(job):
    directory, entries = job
    return sum(check(directory / (key + ".wav"), key, size) for key, size in entries)


def verify(folder, pack, workers, root=ROOT):
    archive = pack not in ("primary", "deep", "burst", "transient")
    prefix = folder if archive else root
    kind = "" if archive else (pack + "-")
    coverage = json.loads((prefix / (kind + "coverage.json")).read_bytes())
    if not archive:
        coverage["survey_sha256"] = coverage["survey"]
    survey = prefix / (kind + "survey.jsonl.gz")
    if coverage["survey_sha256"] != digest(survey):
        raise ValueError("Changed coverage")
    index = folder / "index.sqlite3"
    with closing(sqlite3.connect(f"file:{index.as_posix()}?mode=ro", uri=True)) as db:
        entries = {}
        total = 0
        for key, size in db.execute("SELECT id, (stop-first)/6 FROM channels"):
            total += 1
            if entries.setdefault(key, size) != size:
                raise ValueError("Conflicting sample counts")
    if total != coverage["total"]["channels"]:
        raise ValueError("Incomplete index")
    ordered = sorted(entries.items())
    original = hashlib.sha256("".join(sorted(entries)).encode()).hexdigest()
    if archive and coverage["sorted_ids_sha256"] != original:
        raise ValueError("Changed channel assignment")
    if not archive:
        from .coverage import read_line

        remaining = set(entries)
        for row in read_line(survey):
            for c in row["channels"]:
                remaining.remove(c["id"])
        if remaining:
            raise ValueError("Unknown channel assignment")
    controls = folder / "controls.jsonl"
    if controls.exists():
        with controls.open("rb") as src:
            for row in map(json.loads, src):
                if row["id"] in entries:
                    raise ValueError("Control ID collision")
                entries[row["id"]] = 320000
        ordered = sorted(entries.items())
    audio = folder / "blind/audio"
    count = frames = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = ((audio, ordered[i : i + 64]) for i in range(0, len(ordered), 64))
        for i, size in enumerate(pool.map(batch, tasks)):
            frames += size
            count = min(len(ordered), (i + 1) * 64)
            if (i + 1) % 400 == 0:
                print(pack, count, len(ordered), flush=True)
    ids = hashlib.sha256("".join(sorted(entries)).encode()).hexdigest()
    report = dict(
        pack=pack,
        unique_windows=count,
        channel_instances=total,
        frames_with_controls=frames,
        ids_sha256=ids,
        survey_ids_sha256=original,
        survey_sha256=coverage["survey_sha256"],
    )
    (root / (pack + "-pcm-check.json")).write_bytes((json.dumps(report, indent=2) + "\n").encode())
    print(report, flush=True)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--packs", nargs="+", choices=PACKS, required=True)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    for name in args.packs:
        verify(args.out if name == "primary" else args.out / name, name, args.workers)
