"""Prepare verifiable release parts with anonymous attempts, exclusions and control decisions."""

import argparse
import hashlib
import shutil
import zipfile
from pathlib import Path

from .pair_reads import PACKS, inputs
from .publish import TAG, write
from .resolve import load_json
from .survey import ROOT, digest


def check(path, stamp):
    if not path.is_file() or digest(path) != stamp:
        raise ValueError("Incorrect evidence checksum for " + path.name)


def read_files(folder, work, name, supplement, faint=False, timing=False):
    pair = "op" if timing else "gh" if faint else "cd" if supplement else "ab"
    suffix = "" if pair == "ab" else "-" + pair
    lock = ROOT / (name + suffix + "-read-lock.json")
    meta = load_json(lock)
    yield lock
    for path, stamp in zip(inputs(work, name, pair), meta["passes"], strict=True):
        check(path, stamp)
        yield path
    if meta.get("controls"):
        p = folder / "controls.jsonl"
        check(p, meta["controls_sha256"])
        yield p
    stems = ["supplement", "supplement-controls"] if supplement else ["decisions", "control-judgments"]
    stems = stems[: 2 if meta.get("controls") else 1]
    if supplement:
        stems += [stem.replace("supplement", "corroborated") for stem in stems]
    if faint:
        stems = ["faint-proposed", "faint"]
    if timing:
        stems = ["timing-proposed", "timing"]
    for stem in stems:
        report = folder / (stem + ".json")
        ledger = folder / (stem + ".jsonl.gz")
        obj = load_json(report)
        check(lock, obj["extra_lock" if supplement else "reader_lock"])
        check(ledger, obj["ledger_sha256"])
        if stem == "timing":
            from .confirmed_field import check_report

            check_report(obj)
        yield report
        yield ledger


def key_for(path):
    if path.parent.name.startswith("reader-"):
        return path.parent.name + "/reads.jsonl.gz"
    return path.name


def write_part(path, sources):
    if not path.is_file():
        tmp = path.with_suffix(".partial")
        with zipfile.ZipFile(tmp, "w") as out:
            for key, src in sources.items():
                info = zipfile.ZipInfo(key, date_time=(2026, 12, 12, 0, 0, 0))
                info.external_attr = 0o644 << 16
                info.compress_type = zipfile.ZIP_STORED if src.suffix == ".gz" else zipfile.ZIP_DEFLATED
                with out.open(info, "w") as dst, src.open("rb") as f:
                    shutil.copyfileobj(f, dst, 1 << 20)
        tmp.replace(path)
    records = {}
    with zipfile.ZipFile(path) as z:
        if z.namelist() != list(sources):
            raise ValueError("Changed archive order or membership")
        for key, src in sources.items():
            with z.open(key) as f:
                stamp = hashlib.file_digest(f, "sha256").hexdigest()
            check(src, stamp)
            records[key] = stamp
    return dict(asset=path.name, sha256=digest(path), size=path.stat().st_size, members=records)


def prepare(out, name, readers, assets, supplement=False, faint=False, timing=False):
    folder = out if name == "primary" else out / name
    stem = name + ("-op" if timing else "-gh" if faint else "-cd" if supplement else "") + "-evidence"
    assets.mkdir(exist_ok=True, parents=True)
    sources = {}
    size = 0
    parts = []
    for path in read_files(folder, readers, name, supplement, faint, timing):
        n = path.stat().st_size
        if n > 1_950_000_000:
            raise ValueError("Split the ledger at JSON lines before release")
        if size + n > 1_900_000_000 and sources:
            parts.append(write_part(assets / f"{stem}-{len(parts) + 1:02d}.zip", sources))
            sources = {}
            size = 0
        key = key_for(path)
        if key in sources:
            raise ValueError(key)
        sources[key] = path
        size += n
    parts.append(write_part(assets / f"{stem}-{len(parts) + 1:02d}.zip", sources))
    write(ROOT / (stem + ".json"), dict(tag=TAG, parts=parts))
    print(stem, sum(r["size"] for r in parts), flush=True)


def decisions(out, name, assets):
    """Package decisions about overlap, margins, boundaries and neighbours."""
    selected = out / (name + "-selected")
    clips = out / (name + "-clips")
    sources = {}
    for folder, meta, keys in (
        (selected, "summary", ("choices", "overlaps")),
        (clips, "screen", ("screen",)),
    ):
        src = folder / (meta + ".json")
        obj = load_json(src)
        sources[src.name] = src
        for k in keys:
            f = folder / (k + ".jsonl.gz")
            check(f, obj["ledger" if k == "screen" else k])
            sources[f.name] = f
    lock = load_json(clips / "lock.json")
    check(selected / "choices.jsonl.gz", lock["choices"])
    if any(lock[k] != obj[k] for k in ("catalog", "evidence")):
        raise ValueError("Screen and reference disagree")
    assets.mkdir(exist_ok=True, parents=True)
    stem = name + "-decisions"
    part = write_part(assets / (stem + ".zip"), sources)
    write(ROOT / "accepted" / (stem + ".json"), dict(tag=TAG, parts=[part]))
    print(stem, part["size"], flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("names", nargs="+")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--readers", type=Path)
    ap.add_argument("--assets", type=Path, required=True)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--supplement", action="store_true")
    group.add_argument("--faint", action="store_true")
    group.add_argument("--timing", action="store_true")
    ap.add_argument("--decisions", action="store_true")
    args = ap.parse_args()
    for pack in args.names:
        if args.decisions and pack.replace("-", "").isalnum():
            decisions(args.out, pack, args.assets)
        elif not args.decisions and pack in PACKS and args.readers:
            prepare(args.out, pack, args.readers, args.assets, args.supplement, args.faint, args.timing)
        else:
            ap.error("Expected decisions or a registered search pack and reader directory")
