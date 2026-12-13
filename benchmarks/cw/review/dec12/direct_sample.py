"""Sample anonymous train-only audit clips by risk stratum and a predetermined seed."""

import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import read_line
from .publish import write
from .resolve import load_json
from .survey import digest


def strata(clip):
    m = clip["measurements"]
    speed = m.get("character_wpm")
    snr = m.get("snr_250hz_db")
    jitter = m.get("element_jitter_pct")
    if jitter and jitter > 10:
        yield "irregular"
    if speed and speed <= 10:
        yield "slow"
    if speed and speed > 50:
        yield "very_fast"
    if snr is not None and snr <= 0:
        yield "faint"
    if "stronger-neighbour" in clip["conditions"]:
        yield "stronger_neighbour"
    if snr is not None and snr <= 2:
        yield "weak"
    if speed and speed > 40:
        yield "fast"
    if snr is not None and snr <= 5:
        yield "low_snr"
    if " " in clip["text"]:
        yield "spacing"
    yield "other"


def draw(folder, count, seed, below=None):
    catalog = folder / "catalog.jsonl.gz"
    if digest(catalog) != load_json(folder / "lock.json")["catalog"]:
        raise ValueError("Changed original survey")
    flags = set()
    stats = folder / "screen.json"
    if stats.is_file():
        report = load_json(stats)
        if report["catalog"] != digest(catalog):
            raise ValueError("Screen and survey differ")
        flags = {r["id"] for r in report["flags"]}
    fast = folder / "fast-context.json"
    if fast.is_file():
        results = load_json(fast)
        if results["screen"] != digest(folder / "fast.json"):
            raise ValueError("Fast alternation evidence mismatch")
        flags.update(r["id"] for r in results["results"]["local"]["observations"] if r["priority"])
    pools = defaultdict(list)
    required = {}
    for r in read_line(catalog):
        if r["channel"]["split"] != "train":
            continue
        for c in r["clips"]:
            key = "alternation" if c["id"] in flags else next(strata(c))
            snr = c["measurements"].get("snr_250hz_db")
            if below is not None and (key == "alternation" or snr is not None and snr <= below):
                required[c["id"]] = "alternation" if key == "alternation" else "very_faint"
                continue
            pools[key].append(c["id"])
    if count <= 0 or not len(required) <= count <= len(required) + sum(map(len, pools.values())):
        raise ValueError("Insufficient training examples")
    result = required.copy()
    for values in pools.values():
        values.sort(key=lambda k: hashlib.sha256(f"{seed}:{k}".encode()).digest())
    order = (
        "alternation",
        "irregular",
        "slow",
        "faint",
        "very_fast",
        "stronger_neighbour",
        "weak",
        "fast",
        "low_snr",
        "spacing",
        "other",
    )
    while len(result) < count:
        for name in order:
            if pools[name] and len(result) < count:
                result[pools[name].pop()] = name
    audit = dict(
        catalog=digest(catalog),
        screen=digest(stats) if stats.exists() else None,
        seed=seed,
        counts=Counter(result.values()),
        clips=sorted(result),
        groups=result,
    )
    if fast.is_file():
        audit.update(fast_context=digest(fast))
    if below is not None:
        audit.update(include_all_at_or_below_db=below, required=len(required))
    return audit


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--count", type=int, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument(
        "--below",
        type=float,
        help="Include every train example at or below this SNR and all alternation flags",
    )
    a = p.parse_args()
    record = draw(a.folder, a.count, a.seed, a.below)
    write(a.out, record)
    print(record["counts"])
