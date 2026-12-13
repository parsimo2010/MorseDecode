"""Run a confirmed low-level reader pair, seal evidence and join to original clocks."""

import argparse
import json
import sqlite3
import zlib
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path

from . import integrated_review, quiet_retest
from . import quiet_review as study
from .adjudicate import open_db
from .consensus import end, start
from .coverage import read_line
from .evidence_package import check, key_for, write_part
from .faint_field import collect, observations
from .pair_reads import PACKS, inputs, lookup, readers
from .publish import TAG, write
from .resolve import folder, history, index_prior, load_json, select
from .survey import RATE, ROOT, digest


def confirmation(cfg):
    return quiet_retest.CHECK if cfg == study.LOW else cfg.confirmation


def verified(cfg):
    if cfg == integrated_review.STUDY:
        return integrated_review.verify_test()
    return quiet_retest.checked() if cfg == study.LOW else study.verified_model(cfg)


def methods(cfg):
    return integrated_review.methods() if cfg == integrated_review.STUDY else study.methods(cfg)


def initialize(cfg, directory):
    global BLIND, CONNECTION, PAIR, STUDY
    CONNECTION = open_db(directory / f"frozen-{cfg.pair}.sqlite3")
    CONNECTION.execute("PRAGMA cache_size=-20000")
    BLIND = directory / "blind/audio"
    PAIR = verified(cfg)
    STUDY = cfg


def reconcile(ident):
    duration, first, second = lookup(CONNECTION, ident)
    path = BLIND / (ident + ".wav")
    if STUDY == integrated_review.STUDY:
        row = integrated_review.review(first, second, duration, path)
        kept = integrated_review.retained(row, PAIR)
    else:
        row = study.quiet_features.review(first, second, duration, path, STUDY.pair)
        kept = (
            quiet_retest.retained(row, PAIR) if STUDY == study.LOW else study.retained(STUDY, row, PAIR)
        )
    row["attempts"] = [len(first["chars"]), len(second["chars"])]
    return row, kept


def locks(cfg, work, name):
    directory = folder(work, name)
    return (
        directory,
        ROOT / (name + f"-{cfg.pair}-read-lock.json"),
        ROOT / (name + f"-{cfg.pair}-evidence.json"),
    )


def output_paths(cfg, directory):
    for k in (f"{cfg.name}-proposed", cfg.name):
        for ext in (".json", ".jsonl.gz"):
            yield directory / (k + ext)


def process(cfg, work, pack, reader_root, workers):
    # Do not compare the private reads, label any file, or invoke a confidence
    # model until the entire fixed control experiment has passed.
    verified(cfg)
    directory, lock, _ = locks(cfg, work, pack)
    readers(
        argparse.Namespace(name=pack, out=work, pair=cfg.pair, reads=inputs(reader_root, pack, cfg.pair))
    )
    ids = observations(directory, lock, pack, cfg.pair)
    raw = directory / f"{cfg.name}-proposed.jsonl.gz"
    final = directory / f"{cfg.name}.jsonl.gz"
    with ProcessPoolExecutor(workers, initializer=initialize, initargs=(cfg, directory)) as pool:
        observations_by_id = pool.map(reconcile, ids, chunksize=6, buffersize=32)
        proposed, totals, reasons = collect(observations_by_id, raw, final, cfg.pair)
    if not len(ids) == totals["windows"] == proposed["windows"] or totals["keys"] > proposed["keys"]:
        raise ValueError("Incomplete attempt coverage")
    common = dict(
        name=pack,
        reader_lock=digest(lock),
        items=len(ids),
        methods=methods(cfg),
        coordinator=digest(Path(__file__)),
        confirmation=digest(confirmation(cfg)),
    )
    write(
        directory / f"{cfg.name}-proposed.json",
        dict(**common, totals=proposed, ledger=digest(raw), reasons=reasons),
    )
    write(
        directory / f"{cfg.name}.json",
        dict(**common, totals=totals, ledger=digest(final), input_ledger=digest(raw)),
    )
    print(totals, flush=True)


def check_data(cfg, work, pack, archived):
    directory, lock, manifest = locks(cfg, work, pack)
    report = load_json(directory / f"{cfg.name}.json")
    meta = load_json(lock)
    raw = load_json(directory / f"{cfg.name}-proposed.json")
    if (
        meta["readers"] != cfg.pair
        or meta["survey"] != pack
        or report["input_ledger"] != raw["ledger"]
        or report["totals"]["keys"] > raw["totals"]["keys"]
    ):
        raise ValueError("Changed low-level review")
    for data, key in ((report, cfg.name), (raw, f"{cfg.name}-proposed")):
        if (
            data["name"] != pack
            or data["reader_lock"] != digest(lock)
            or data["methods"] != methods(cfg)
            or data["coordinator"] != digest(Path(__file__))
            or data["confirmation"] != digest(confirmation(cfg))
            or not data["items"] == data["totals"]["windows"] == meta["channels"]
        ):
            raise ValueError("Unsealed decisions")
        check(directory / (key + ".jsonl.gz"), data["ledger"])
    if archived:
        package = load_json(manifest)
        if package["tag"] != TAG:
            raise ValueError("Unexpected release")
        frozen = {}
        for part in package["parts"]:
            if frozen.keys() & part["members"].keys():
                raise ValueError("Repeated member")
            frozen.update(part["members"])
        for item in [lock, *output_paths(cfg, directory)]:
            check(item, frozen[item.name])
        if [frozen[key_for(p)] for p in inputs(work, pack, cfg.pair)] != meta["passes"]:
            raise ValueError("Changed readings")
    return report


def archive(cfg, work, pack, reader_root, assets):
    directory, lock, manifest = locks(cfg, work, pack)
    verified(cfg)
    check_data(cfg, work, pack, False)
    meta = load_json(lock)
    paths = [lock]
    for src, code in zip(inputs(reader_root, pack, cfg.pair), meta["passes"], strict=True):
        check(src, code)
        paths.append(src)
    if meta.get("controls"):
        check(directory / "controls.jsonl", meta["controls_sha256"])
        paths.append(directory / "controls.jsonl")
    paths.extend(output_paths(cfg, directory))
    sources = {}
    parts = []
    size = 0
    for src in paths:
        n = src.stat().st_size
        if n > 1_900_000_000:
            raise ValueError("Split the ledger before uploading")
        if size + n > 1_900_000_000:
            parts.append(
                write_part(assets / f"{pack}-{cfg.pair}-evidence-{len(parts) + 1:02d}.zip", sources)
            )
            sources = {}
            size = 0
        if key_for(src) in sources:
            raise ValueError("Ambiguous names")
        sources[key_for(src)] = src
        size += n
    parts.append(write_part(assets / f"{pack}-{cfg.pair}-evidence-{len(parts) + 1:02d}.zip", sources))
    write(manifest, dict(tag=TAG, parts=parts))
    check_data(cfg, work, pack, True)
    print(pack, len(parts), sum(p["size"] for p in parts), flush=True)


def index(cfg, db, work, pack):
    report = check_data(cfg, work, pack, True)
    directory = folder(work, pack)
    counts = Counter()
    with closing(open_db(directory / "index.sqlite3")) as mapping:
        mapping.row_factory = sqlite3.Row
        for row in read_line(directory / f"{cfg.name}.jsonl.gz"):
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
                c.update(pack=pack, reader_study=cfg.name, tuning=c["center"] + c["k"] / c["n"])
                for i, g in enumerate(row["agreed"]):
                    keys = g["keys"]
                    if g["readers"] != cfg.pair or g["witnesses"] != [cfg.pair] * len(keys):
                        raise ValueError("Invalid witness")
                    key = f"{pack}/{row['id']}/{i}/{c['stream']}/{c['first']}/{c['center']}/{c['k']}/{cfg.name}/{cfg.pair}"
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
        readers=cfg.pair,
        veto=digest(cfg.model),
        confirmation=report["confirmation"],
        **counts,
    )


def resolve(cfg, args):
    verified(cfg)
    args.out.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.out / "witnesses.sqlite3")) as db:
        db.execute("PRAGMA cache_size=-200000")
        db.execute("DROP TABLE IF EXISTS witnesses")
        db.execute("CREATE TABLE witnesses(source text,t0 real,t1 real,payload blob)")
        reports = {pack: index(cfg, db, args.work, pack) for pack in args.packs}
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
    studies = {**study.STUDIES, "mn": integrated_review.STUDY}
    parser.add_argument("--pair", choices=studies, default="yz")
    options = parser.parse_args()
    cfg = studies[options.pair]
    if len(set(options.packs)) != len(options.packs):
        parser.error("Duplicate survey pack")
    if options.action == "judge":
        if not options.assets or not options.readers:
            parser.error("Specify --assets and --readers")
        for name in options.packs:
            process(cfg, options.work, name, options.readers, options.workers)
            archive(cfg, options.work, name, options.readers, options.assets)
    else:
        if not options.previous or not options.exclude or not options.out:
            parser.error("Include --previous, --out and all earlier, overlapping decisions in --exclude")
        resolve(cfg, options)
