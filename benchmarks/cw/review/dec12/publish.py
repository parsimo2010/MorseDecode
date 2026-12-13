"""Publish a locked search extension, its portable database index and lossless WAV parts."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

from ... import benchmark
from .coverage import read_line
from .extract import digest_list
from .resolve import load_json
from .survey import digest

LIBRARY = benchmark.HERE
TAG = "cw-survey-20261212"
LIMIT = 512 * 1024**2


def write(path, data):
    temp = path.with_suffix(".partial")
    temp.write_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode())
    temp.replace(path)


def part(path, root):
    if path.suffix == ".json":
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        entries = json.loads(raw)["recordings"]
        stamp = hashlib.sha256(raw).hexdigest()
        fmt = "json"
    else:
        entries = list(read_line(path))
        stamp = digest(path)
        fmt = "jsonl.gz"
    return dict(
        path=path.relative_to(root).as_posix(),
        format=fmt,
        sha256=stamp,
        recordings=len(entries),
        clips=sum(len(r["clips"]) for r in entries),
    )


def records(source):
    lock = load_json(source / "lock.json")
    for kind in ("catalog", "evidence"):
        if digest(source / (kind + ".jsonl.gz")) != lock[kind]:
            raise ValueError("Unsealed review evidence")
    entries = list(read_line(source / "catalog.jsonl.gz"))
    benchmark.validate({"version": 1, "recordings": entries})
    actual = [c["pcm_sha256"] for r in entries for c in r["clips"]]
    if digest_list(actual) != lock["pcm"] or len(set(actual)) != len(actual):
        raise ValueError("Changed or duplicate PCM")
    return entries


def copy_file(path, out, *, link=False):
    if out.exists():
        if not path.samefile(out) and digest(out) != digest(path):
            raise ValueError("Different file at " + str(out))
    elif link:
        try:
            os.link(path, out)
        except OSError:
            shutil.copyfile(path, out)
    else:
        shutil.copyfile(path, out)


def install(source, name, root, local_audio=True):
    entries = records(source)
    pub = root / "review" / "dec12" / "accepted"
    pub.mkdir(exist_ok=True, parents=True)
    for suffix in ("catalog.jsonl.gz", "evidence.jsonl.gz", "lock.json"):
        copy_file(source / suffix, pub / (name + "-" + suffix))
    if local_audio:
        (root / "audio").mkdir(parents=True, exist_ok=True)
        for i, r in enumerate(entries):
            for c in r["clips"]:
                f = benchmark.audio_path(c)
                copy_file(source / f, root / f, link=True)
                benchmark.clip_audio(root, r, c)
            if i and i % 5000 == 0:
                print(name, "installed", i, flush=True)
    return pub / (name + "-catalog.jsonl.gz")


def zip_groups(entries):
    group = []
    size = 0
    for rec in entries:
        for c in rec["clips"]:
            length = (c["end_frame"] - c["start_frame"]) * 2 + 44
            if size + length > LIMIT and group:
                yield group
                size = 0
                group = []
            group.append((rec, c))
            size += length
    if group:
        yield group


def package(source, name, assets):
    assets.mkdir(exist_ok=True, parents=True)
    files = []
    for index, group in enumerate(zip_groups(records(source)), 1):
        target = assets / f"{name}-audio-{index:03d}.zip"
        if not target.exists():
            tmp = target.with_suffix(".partial")
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as z:
                for r, c in group:
                    path = benchmark.audio_path(c)
                    raw = (source / path).read_bytes()
                    if (
                        len(raw) != 44 + 2 * (c["end_frame"] - c["start_frame"])
                        or benchmark.digest(raw[44:]) != c["pcm_sha256"]
                    ):
                        raise ValueError("Unexpected WAV header or PCM")
                    info = zipfile.ZipInfo(path.as_posix(), date_time=(2026, 12, 12, 0, 0, 0))
                    info.external_attr = 0o644 << 16
                    z.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=3)
            tmp.replace(target)
        with zipfile.ZipFile(target) as z:
            expected = [benchmark.audio_path(c).as_posix() for _, c in group]
            if z.namelist() != expected:
                raise ValueError("Changed ZIP contents")
            for file, (_, c) in zip(expected, group, strict=True):
                if benchmark.digest(z.read(file)[44:]) != c["pcm_sha256"]:
                    raise ValueError("WAV payload differs from accepted clip")
        row = dict(
            asset=target.name, sha256=digest(target), size=target.stat().st_size, count=len(group)
        )
        files.append(row)
        print(row, flush=True)
    write(
        assets / (name + "-audio.json"),
        dict(tag=TAG, files=files, catalog=digest(source / "catalog.jsonl.gz")),
    )
    return files


def reviewed_exclusions(folder, stages):
    prior = None
    clips = []
    for stage in stages:
        path = folder / stage / "withhold.json"
        excluded = load_json(path)
        if digest(path.with_name("audit.json")) != excluded["audit"]:
            raise ValueError("Spot check evidence changed")
        if prior and (excluded["previous"] != digest(prior) or excluded["clips"][: len(clips)] != clips):
            raise ValueError("Missing previous spot exclusions")
        clips = excluded["clips"]
        prior = path
    if prior is None or len({r["id"] for r in clips}) != len(clips):
        raise ValueError("Invalid spot check chain")
    return prior, len(clips)


def cumulative_stages(names, rounds):
    """Verify the whole prefix even if hosted material is absent from an index."""
    end = max((i + 1 for i, (name, _) in enumerate(rounds) if name in names), default=0)
    stages = ["spot"]
    for name, extra in rounds[:end]:
        if name not in names and not hosted(name):
            raise ValueError("Cumulative exclusions also require " + name)
        stages.extend(extra)
    return stages


def hosted(name):
    return name == "external" or name.startswith("external-")


def exclusions_for_index(folder, names):
    """Verify every earlier decision. Project only over omitted hosted groups."""
    path, count = reviewed_exclusions(folder, audit_stages(names))
    decisions = load_json(path)["clips"]
    missing = {c["part"] for c in decisions if c["part"] not in names}
    if not missing:
        return path, count
    if not all(hosted(n) for n in missing) or any(hosted(n) for n in names):
        raise ValueError("Index omits some but not all hosted decisions or a required local group")
    clips = [c for c in decisions if c["part"] in names]
    scoped = path.with_name("local-only.json")
    write(scoped, dict(cumulative=digest(path), omitted=sorted(missing), clips=clips))
    return scoped, len(clips)


def audit_stages(names):
    """A later evidence round depends on the earlier cumulative manifest."""
    rounds = [
        ("hdsdr-extra", ["spot2", "spot3"]),
        ("hdsdr-sweeps", ["spot4"]),
        ("historical-sweeps", ["spot5"]),
        ("hdsdr-deep", ["spot6"]),
        ("wide", ["spot7"]),
        ("wide-sweeps", ["spot8"]),
        ("hdsdr-burst", ["spot9"]),
        ("historical-extra", ["spot10"]),
        ("external", ["spot11"]),
        ("hdsdr-faint", ["spot12"]),
        ("hdsdr-timing", ["spot13"]),
        ("historical-faint", ["spot14"]),
        ("historical-timing", ["spot15"]),
        ("hdsdr-quiet", ["spot16"]),
        ("hdsdr-swing", ["spot17"]),
    ]
    return cumulative_stages(names, rounds)


def index(root, names, output):
    catalog = [part(root / "corpus.json", root)]
    for name in names:
        path = root / "review" / "dec12" / "accepted" / (name + "-catalog.jsonl.gz")
        catalog.append(part(path, root))
    manifest = dict(version=1, parts=catalog)
    if "hdsdr" in names and "historical" in names:
        path, count = exclusions_for_index(root / "review" / "dec12", names)
        manifest["withhold"] = dict(
            path=path.relative_to(root).as_posix(), sha256=digest(path), clips=count
        )
    write(root / output, manifest)
    data = benchmark.corpus(root / output)
    observed = Counter()
    samples = set()
    for r in data["recordings"]:
        key = r.get("channel", {}).get("split", "prior")
        for c in r["clips"]:
            observed[key] += 1
            if c["pcm_sha256"] in samples and key != "prior":
                raise ValueError("New PCM duplicate in combined collection")
            samples.add(c["pcm_sha256"])
    print("validated", output, observed, flush=True)


def database(catalog, out):
    data = benchmark.corpus(catalog)
    benchmark.export(catalog, data, out)
    path = out / "corpus.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        if (
            db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchall()
        ):
            raise ValueError("SQLite integrity failure")
        counts = {
            t: db.execute("SELECT count(*) FROM " + t).fetchone()[0]
            for t in ("recordings", "clips", "clip_measurements")
        }
        actual = {i: (s, t) for i, s, t in db.execute("SELECT id,pcm_sha256,text FROM clips")}
        for r in data["recordings"]:
            for c in r["clips"]:
                if actual.pop(c["id"]) != (c["pcm_sha256"], c["text"]):
                    raise ValueError("Database content differs from the input")
                benchmark.clip_audio(out, r, c)
        if (
            actual
            or counts["clips"] != counts["clip_measurements"]
            or counts["recordings"] != len(data["recordings"])
        ):
            raise ValueError("Count mismatch")
    summary = dict(
        rows=counts,
        db=digest(path),
        index=digest(catalog),
        inputs=digest(out / "inputs.jsonl"),
        catalog=digest(out / "corpus.json"),
    )
    write(out / "verified.json", summary)
    print(summary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=LIBRARY)
    sub = p.add_subparsers(dest="command", required=True)
    for op in ("install", "package"):
        cmd = sub.add_parser(op)
        cmd.add_argument("source", type=Path)
        cmd.add_argument("name")
        if op == "package":
            cmd.add_argument("assets", type=Path)
        else:
            cmd.add_argument("--metadata-only", action="store_true")
    cmd = sub.add_parser("index")
    cmd.add_argument("names", nargs="+")
    cmd.add_argument("--output", default="expanded.json")
    cmd = sub.add_parser("database")
    cmd.add_argument("catalog", type=Path)
    cmd.add_argument("out", type=Path)
    args = p.parse_args()
    if args.command == "index":
        index(args.root, args.names, args.output)
    elif args.command == "package":
        package(args.source, args.name, args.assets)
    elif args.command == "database":
        database(args.catalog, args.out)
    else:
        install(args.source, args.name, args.root, not args.metadata_only)


if __name__ == "__main__":
    main()
