"""Reconcile ten sealed acoustic readings, preserving the witnesses of each mark."""

import argparse
import hashlib
import json
import sqlite3
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

from .adjudicate import open_db
from .consensus import end, start
from .coverage import read_line
from .evidence_package import check, key_for, write_part
from .faint_field import collect
from .joint_features import READERS, assess
from .joint_review import CHECK, MODEL, approved, methods, retained
from .pair_reads import PACKS, inputs, read_pack
from .publish import TAG, write
from .quiet_review import sealed
from .resolve import folder, history, index_prior, load_json, select
from .survey import RATE, ROOT, digest

STAGE = "joint"


def supported(group):
    if group["readers"] != READERS or len(group["witnesses"]) != len(group["keys"]):
        return False
    for k, observed in zip(group["keys"], group["witnesses"], strict=True):
        positions, certain = k["positions"], k["certain"]
        if (
            len(positions) < 3
            or len(set(certain)) < 2
            or not set(certain) <= positions.keys()
            or not positions.keys() <= set(READERS)
            or "".join(positions) != observed
            or certain[:2] != k["pair"]
            or [positions[l] for l in k["pair"]] != [k["a"], k["b"]]
        ):
            return False
    return True


def locks(work, pack):
    return (
        folder(work, pack),
        ROOT / f"{pack}-{READERS}-read-lock.json",
        ROOT / f"{pack}-{READERS}-evidence.json",
    )


def members(manifest):
    info = load_json(manifest)
    if info["tag"] != TAG:
        raise ValueError("Unexpected release")
    result = {}
    for part in info["parts"]:
        if result.keys() & part["members"].keys():
            raise ValueError("Duplicate archive member")
        result.update(part["members"])
    return result


def validate(pack):
    dependencies = {}
    passes = []
    survey = None
    for i in range(0, len(READERS), 2):
        pair = READERS[i : i + 2]
        lock = ROOT / f"{pack}-{pair}-read-lock.json"
        manifest = ROOT / f"{pack}-{pair}-evidence.json"
        frozen = members(manifest)
        check(lock, frozen[lock.name])
        m = load_json(lock)
        current = {k: m.get(k) for k in ("channels", "controls", "controls_sha256", "ids_sha256")}
        if (
            m["readers"] != pair
            or m["survey"] != pack
            or survey is not None
            and survey != current
            or [frozen[key_for(path)] for path in inputs(ROOT, pack, pair)] != m["passes"]
        ):
            raise ValueError("Changed acoustic readings or candidate inventory")
        survey = current
        passes.extend(m["passes"])
        dependencies[manifest.name] = digest(manifest)
    if len(set(passes)) != len(READERS):
        raise ValueError("Repeated reading")
    return dict(survey=pack, readers=READERS, passes=passes, dependencies=dependencies, **survey)


def durations(directory, meta):
    with closing(open_db(directory / "index.sqlite3")) as db:
        audio = {i: (b - a) // 6 / 8000 for i, a, b in db.execute("SELECT id,first,stop FROM channels")}
    if len(audio) != meta["channels"]:
        raise ValueError("Physical inventory changed")
    if meta["controls"]:
        file = directory / "controls.jsonl"
        check(file, meta["controls_sha256"])
        with file.open("rb") as f:
            for entry in map(json.loads, f):
                audio[entry["id"]] = None
        if len(audio) != meta["channels"] + meta["controls"]:
            raise ValueError("Control inventory changed")
    if hashlib.sha256("".join(sorted(audio)).encode()).hexdigest() != meta["ids_sha256"]:
        raise ValueError("Candidate digest mismatch")
    return audio


def observations(paths, lengths, root):
    streams = [read_pack(p) for p in paths]
    for ident, obs in zip(sorted(lengths), zip(*streams, strict=True), strict=True):
        if any(row["id"] != ident for row, _ in obs):
            raise ValueError("Mismatched observations")
        if lengths[ident] is not None:
            yield (root / (ident + ".wav"), lengths[ident], [r for r, _ in obs])


def initialize():
    global CALIBRATION
    CALIBRATION = approved()


def reconcile(job):
    row = assess(job)
    kept = retained(row, CALIBRATION)
    # The input PCM, sealed passes, methods, unrounded timings and classifier
    # recreate the expanded covariates. Keep the scores for *all* proposals.
    del row["measurements"]
    return row, kept


def metadata(lock, pack, meta):
    return dict(
        name=pack,
        reader_lock=digest(lock),
        items=meta["channels"],
        methods=methods(),
        coordinator=digest(Path(__file__)),
        confirmation=digest(CHECK),
    )


def process(work, pack, reader_root, workers):
    approved()
    directory, lock, _ = locks(work, pack)
    meta = validate(pack)
    paths = inputs(reader_root, pack, READERS)
    for path, code in zip(paths, meta["passes"], strict=True):
        check(path, code)
    lengths = durations(directory, meta)
    sealed(lock, meta)
    raw = directory / "joint-proposed.jsonl.gz"
    final = directory / "joint.jsonl.gz"
    jobs = observations(paths, lengths, directory / "blind/audio")
    with ProcessPoolExecutor(workers, initializer=initialize) as pool:
        proposed, totals, reasons = collect(
            pool.map(reconcile, jobs, chunksize=6, buffersize=32), raw, final, READERS
        )
    if (
        not meta["channels"] == totals["windows"] == proposed["windows"]
        or totals["keys"] > proposed["keys"]
    ):
        raise ValueError("Incomplete joint judgments")
    common = metadata(lock, pack, meta)
    write(
        directory / "joint-proposed.json",
        dict(**common, totals=proposed, ledger=digest(raw), reasons=reasons),
    )
    write(
        directory / "joint.json",
        dict(**common, totals=totals, ledger=digest(final), input_ledger=digest(raw)),
    )
    print(totals, flush=True)


def files(directory, lock):
    return [lock] + [
        directory / (k + ext) for k in ("joint", "joint-proposed") for ext in (".json", ".jsonl.gz")
    ]


def check_data(work, pack, archived):
    directory, lock, manifest = locks(work, pack)
    meta = validate(pack)
    report = load_json(directory / "joint.json")
    raw = load_json(directory / "joint-proposed.json")
    if (
        meta != load_json(lock)
        or report["input_ledger"] != raw["ledger"]
        or report["totals"]["keys"] > raw["totals"]["keys"]
    ):
        raise ValueError("Changed decisions")
    common = metadata(lock, pack, meta)
    for data, key in ((report, "joint"), (raw, "joint-proposed")):
        if any(data[k] != v for k, v in common.items()) or data["totals"]["windows"] != meta["channels"]:
            raise ValueError("Unsealed decision")
        check(directory / (key + ".jsonl.gz"), data["ledger"])
    if archived:
        frozen = members(manifest)
        for f in files(directory, lock):
            check(f, frozen[f.name])
    return report


def archive(work, pack, assets):
    directory, lock, manifest = locks(work, pack)
    approved()
    check_data(work, pack, False)
    part = write_part(
        assets / f"{pack}-{READERS}-evidence-01.zip", {p.name: p for p in files(directory, lock)}
    )
    write(manifest, dict(tag=TAG, parts=[part]))
    check_data(work, pack, True)
    print(pack, 1, part["size"], flush=True)


def index(db, work, pack):
    report = check_data(work, pack, True)
    directory = folder(work, pack)
    counts = Counter()
    with closing(open_db(directory / "index.sqlite3")) as mapping:
        mapping.row_factory = sqlite3.Row
        for row in read_line(directory / f"{STAGE}.jsonl.gz"):
            counts["windows"] += 1
            if not row["agreed"]:
                continue
            rows = mapping.execute("SELECT * FROM channels WHERE id=?", (row["id"],)).fetchall()
            if not rows:
                raise ValueError("Missing approved source")
            for entry in rows:
                c = dict(entry)
                c.setdefault("search", pack)
                c.setdefault("stream", 0)
                c.setdefault("center", 0)
                c.update(pack=pack, reader_study=STAGE, tuning=c["center"] + c["k"] / c["n"])
                for i, g in enumerate(row["agreed"]):
                    keys = g["keys"]
                    if not supported(g):
                        raise ValueError("Invalid witness")
                    key = f"{pack}/{row['id']}/{i}/{c['stream']}/{c['first']}/{c['center']}/{c['k']}/{STAGE}/{READERS}"
                    t0 = c["first"] / RATE + start(keys[0])
                    t1 = c["first"] / RATE + end(keys[-1])
                    if not c["first"] / RATE <= t0 < t1 <= c["stop"] / RATE:
                        raise ValueError("Invalid observation clock")
                    datum = dict(ref=key, channel=c, group=g)
                    data = zlib.compress(json.dumps(datum, separators=(",", ":")).encode(), 1)
                    db.execute("INSERT INTO witnesses VALUES (?,?,?,?)", (c["source"], t0, t1, data))
                    counts.update(observations=1, keys=len(keys))
    if counts["windows"] != report["items"]:
        raise ValueError("Coverage changed")
    db.commit()
    return dict(
        reader_lock=report["reader_lock"],
        ledger=report["ledger"],
        readers=READERS,
        veto=digest(MODEL),
        confirmation=report["confirmation"],
        **counts,
    )


def resolve(args):
    approved()
    args.out.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.out / "witnesses.sqlite3")) as db:
        db.execute("PRAGMA cache_size=-200000")
        db.execute("DROP TABLE IF EXISTS witnesses")
        db.execute("CREATE TABLE witnesses(source text,t0 real,t1 real,payload blob)")
        reports = {pack: index(db, args.work, pack) for pack in args.packs}
        db.execute("CREATE INDEX origin ON witnesses(source)")
        db.commit()
        prior = index_prior(db, args.exclude)
        stats = select(db, args.work, args.out, history(args.previous), prior)
    write(
        args.out / "summary.json",
        dict(
            catalog=digest(args.previous),
            exclusions=prior,
            observations=reports,
            decisions=stats,
            choices=digest(args.out / "choices.jsonl.gz"),
            overlaps=digest(args.out / "overlaps.jsonl.gz"),
        ),
    )
    print(stats, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("judge", "resolve"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--packs", nargs="+", required=True, choices=PACKS)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--exclude", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--readers", type=Path)
    options = parser.parse_args()
    if len(set(options.packs)) != len(options.packs):
        parser.error("Duplicate survey pack")
    if options.action == "judge":
        if not options.assets or not options.readers:
            parser.error("Specify --assets and --readers")
        for name in options.packs:
            process(options.work, name, options.readers, options.workers)
            archive(options.work, name, options.assets)
    else:
        if not options.previous or not options.exclude or not options.out:
            parser.error("Include --previous, --out and all earlier, overlapping decisions in --exclude")
        resolve(options)
