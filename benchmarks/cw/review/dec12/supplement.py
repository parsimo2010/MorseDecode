"""Review further independent passes after freezing both, retaining every pair's evidence.

There is no voting by decoded words or weighting by plausibility. Each pair must
witness its own mark edges, key-up troughs, centre frequency and carrier peak.
The extension supplements the first review. It cannot replace earlier copy.
"""

import argparse
import json
import math
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from functools import lru_cache
from itertools import combinations
from pathlib import Path

from .adjudicate import open_db
from .consensus import Evidence, end, examine, samples, start, text
from .coverage import compressed, write_line
from .pair_reads import PACKS, lookup
from .read_audit import compare, strata
from .resolve import ambiguous_boundaries, consecutive, load_json, split_gaps
from .survey import ROOT, digest

DBS = None
AUDIO = None


def initialize(folder):
    global DBS, AUDIO
    DBS = [open_db(folder / filename) for filename in ("frozen.sqlite3", "frozen-cd.sqlite3")]
    AUDIO = folder / "blind/audio"


def lock_readers(folder, name):
    locks = {}
    for suffix in ("", "-cd"):
        path = ROOT / (name + suffix + "-read-lock.json")
        meta = load_json(path)
        with closing(open_db(folder / ("frozen" + suffix + ".sqlite3"))) as db:
            frozen = json.loads(db.execute("SELECT data FROM metadata").fetchone()[0])
            if meta != frozen or meta["survey"] != name:
                raise ValueError("Different anonymous inputs")
        locks[suffix] = meta
    if len(set(locks[""]["passes"] + locks["-cd"]["passes"])) != 4:
        raise ValueError("Duplicate passes")
    for key in ("ids_sha256", "channels", "controls", "controls_sha256"):
        if locks[""].get(key) != locks["-cd"].get(key):
            raise ValueError(f"Read packs have different {key}")
    return locks


def intersects(a, b):
    return min(end(a), end(b)) - max(start(a), start(b)) >= min(0.008, 0.34 * min(a["unit"], b["unit"]))


def same_key(a, b):
    if a["pattern"] != b["pattern"] or abs(a["hz"] - b["hz"]) > 9:
        return False
    limit = max(0.009, min(0.032, 0.5 * min(a["unit"], b["unit"])))
    return all(abs(x - y) <= limit for m, n in zip(a["marks"], b["marks"]) for x, y in zip(m, n))


def rank(group):
    s = group["stats"]
    return (
        min(8, len(group["keys"]))
        + 0.2 * min(16, s["contrast_db"])
        + 0.16 * min(26, s["carrier_peak_db"])
        + s["on_fraction"]
        + s["troughs"]
        - s["phase_hz"] * 0.19
        - s["units_mad"] * 0.7
    )


def extend(by_pair, *, min_witnesses=2):
    """Suppress duplicates, paired conflicts, shaky single fragments and unclear gaps."""
    rows = [(pair, idx, g) for pair, obs in by_pair.items() for idx, g in enumerate(obs["agreed"])]
    pool = defaultdict(list)
    for pair, idx, g in rows:
        for k in g["keys"]:
            for sec in range(math.floor(start(k)), math.floor(end(k)) + 1):
                pool[sec].append((pair, k))
    reasons = Counter()
    claimed = [k for g in by_pair["ab"]["agreed"] for k in g["keys"]]
    extra = []
    for pair, idx, g in sorted(rows, key=lambda item: (-rank(item[2]), item[0], item[1])):
        if pair == "ab":
            continue
        keys = g["keys"]
        verified = {}
        for i, k in enumerate(keys):
            if any(intersects(k, earlier) for earlier in claimed):
                reasons["covered"] += 1
                continue
            others = set(pair)
            disputed = False
            for sec in range(math.floor(start(k)), math.floor(end(k)) + 1):
                for other, obs in pool[sec]:
                    if other == pair or not intersects(k, obs):
                        continue
                    if not same_key(k, obs):
                        disputed = True
                    else:
                        others.update(other)
            if disputed:
                reasons["conflicting-pairs"] += 1
            elif len(others) < min_witnesses:
                reasons["insufficient-passes"] += 1
            else:
                verified[i] = "".join(sorted(others))
        gaps = dict(ambiguous_boundaries(keys))
        for i, k in enumerate(keys[:-1]):
            if i not in verified or i + 1 not in verified:
                continue
            for other, _, grp in rows:
                if other == pair:
                    continue
                for l, r in zip(grp["keys"], grp["keys"][1:]):
                    if (
                        l["space"] != k["space"]
                        and abs(start(l) - start(k)) < 0.035
                        and same_key(k, l)
                        and same_key(keys[i + 1], r)
                    ):
                        gaps[i] = "pair-dispute"
        for indices in consecutive(verified):
            for group in split_gaps(indices, gaps):
                subset = [keys[i] for i in group]
                if len(group) < 2 or sum(len(k["pattern"]) for k in subset) < 4:
                    reasons["fragment"] += len(subset)
                    continue
                s = g["stats"]
                if len(group) <= 3 and (
                    s["contrast_db"] < 7
                    or s["carrier_peak_db"] < 13
                    or s["troughs"] < 0.70
                    or s["phase_hz"] > 6.5
                ):
                    reasons["marginal-fragment"] += len(subset)
                    continue
                extra.append(
                    dict(
                        text=text(subset),
                        keys=subset,
                        stats=s,
                        decision="supported",
                        readers=pair,
                        proposal=idx,
                        witnesses=[verified[i] for i in group],
                    )
                )
                claimed.extend(subset)
    extra.sort(key=lambda g: start(g["keys"][0]))
    return extra, dict(reasons)


def reconcile(ident):
    duration, a, b = lookup(DBS[0], ident)
    other, c, d = lookup(DBS[1], ident)
    if other != duration:
        raise ValueError("Time spans differ")
    passes = dict(a=a, b=b, c=c, d=d)
    path = AUDIO / (ident + ".wav")

    @lru_cache(maxsize=1)
    def waveform():
        return Evidence(samples(path, ident))

    obs = {}
    for i, j in combinations(passes, 2):
        obs[i + j] = examine(passes[i], passes[j], duration, path, signal=waveform)
    waveform.cache_clear()
    groups, reasons = extend(obs)
    return dict(id=ident, pairs=obs, agreed=groups, exclusions=reasons)


def score(row, truth, acc):
    base = row["pairs"]["ab"]["agreed"]
    extra = row["agreed"]
    sets = {k: v["agreed"] for k, v in row["pairs"].items()}
    sets.update(extra=extra, combined=base + extra)
    for k, groups in sets.items():
        stats = compare([g["keys"] for g in groups], truth["keys"])
        for tag in strata(truth):
            acc[k][tag].update(stats)


def run(folder, name, workers, controls):
    lock = lock_readers(folder, name)
    with closing(open_db(folder / "frozen.sqlite3")) as db:
        ids = [
            r[0]
            for r in db.execute(
                "SELECT id FROM recordings WHERE synthetic=? ORDER BY rowid", (int(controls),)
            )
        ]
    if not ids:
        raise ValueError("No WAVs")
    counts = Counter()
    exclusions = Counter()
    audit = defaultdict(lambda: defaultdict(Counter))
    if controls:
        if digest(folder / "controls.jsonl") != lock[""]["controls_sha256"]:
            raise ValueError("Control truth changed")
        with (folder / "controls.jsonl").open("rb") as f:
            truth = {r["id"]: r for r in map(json.loads, f)}
        if set(truth) != set(ids):
            raise ValueError("Different controls")
    stem = "supplement-controls" if controls else "supplement"
    path = folder / (stem + ".jsonl.gz")
    starttime = time.monotonic()
    with (
        ProcessPoolExecutor(workers, initializer=initialize, initargs=(folder,)) as pool,
        compressed(path) as dst,
    ):
        for row in pool.map(reconcile, ids, chunksize=16):
            if controls:
                score(row, truth[row["id"]], audit)
            counts.update(
                windows=1,
                supported=int(bool(row["agreed"])),
                groups=len(row["agreed"]),
                keys=sum(len(g["keys"]) for g in row["agreed"]),
            )
            exclusions.update(row["exclusions"])
            write_line(dst, row)
            if counts["windows"] % 5000 == 0:
                print(dict(counts), round(time.monotonic() - starttime, 2), flush=True)
    report = dict(
        name=name,
        reader_lock=digest(ROOT / (name + "-read-lock.json")),
        extra_lock=digest(ROOT / (name + "-cd-read-lock.json")),
        ledger_sha256=digest(path),
        totals=counts,
        excluded=exclusions,
    )
    if controls:
        report["measurements"] = audit
    raw = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    (folder / (stem + ".json")).write_bytes(raw)
    if controls:
        (ROOT / (name + "-supplement-audit.json")).write_bytes(raw)
        for group in ("ab", "cd", "extra", "combined"):
            print(group, dict(audit[group]["keyed"]), dict(audit[group].get("negative", {})), flush=True)
    print(counts, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--name", choices=PACKS, required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--controls", action="store_true")
    args = ap.parse_args()
    run(
        args.out if args.name == "primary" else args.out / args.name,
        args.name,
        args.workers,
        args.controls,
    )
