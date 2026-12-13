"""Evaluate two independently designed weak-signal readers using timed marks alone.

Do not load the reference keys until both complete ledgers are frozen. Fit a
veto exclusively to the first set of hidden simulations and keep the second
cycle separate. No feature names a symbol, word, source, or receiver.
"""

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import numpy as np

from .adjudicate import check_copy
from .consensus import Evidence, divide, end, matching, samples, start, text, valid
from .corroboration import Confidence, Witnesses, at, db, level
from .coverage import compressed, read_line, write_line
from .pair_reads import read_pack, verify
from .publish import write
from .read_audit import compare, strata
from .resolve import ambiguous_boundaries, consecutive, load_json, split_gaps
from .survey import ROOT, digest

DIVIDE = 796359
FIRST = 795000
N = 1359
LIMIT = 0.992


def integrated(base, key):
    """Compare coherent mark and silence estimates with equal integration times.

    Reuse the complex channel before envelope smoothing. The shorter window in
    each adjacent key-up gap reduces contamination from the preceding symbol.
    """
    unit = key["unit"]
    powers, ratios, angles, borders = [], [], [], []
    delta = key["hz"] - 700
    begin = max(0, round((start(key) - unit) * 1000))
    stop = min(len(base), round((end(key) + unit) * 1000))
    if stop <= begin:
        raise ValueError("Key outside carrier")
    carrier = base[begin:stop] * np.exp((-2j * np.pi / 1000) * delta * np.arange(begin, stop))
    for a, b in key["marks"]:
        mid = 0.5 * (a + b) - begin / 1000
        width = min(0.72 * unit, 0.78 * (b - a))

        def coherent(t):
            z = at(carrier, t - 0.5 * width, t + 0.5 * width)
            return np.mean(z) if len(z) else 0j

        on = coherent(mid)
        left = coherent(a - begin / 1000 - 0.52 * unit)
        right = coherent(b - begin / 1000 + 0.52 * unit)
        powers.append(abs(on) ** 2)
        angles.append(on)
        off = [abs(left) ** 2, abs(right) ** 2]
        ratios.append(db(abs(on) ** 2, sum(off) * 0.5))
        borders.append(db(abs(on) ** 2, max(off)))
    return dict(
        integrated_low=min(ratios),
        integrated_mid=statistics.median(ratios),
        border_min=min(borders),
        mark_fading=db(min(powers), max(powers)),
        consistency=float(abs(np.mean(angles)) ** 2 / (level(np.asarray(angles)) + 1e-12)),
    )


def groups(a, b, duration, signal):
    paired, why, _ = matching(a, b, duration)
    result = []
    for seq in divide(paired):
        if len(seq) < 2:
            why["isolated"] = why.get("isolated", 0) + len(seq)
            continue
        evidence = signal()
        cuts = set(evidence.interruptions(seq))
        cuts.update(dict(ambiguous_boundaries(seq)))
        for subset in split_gaps(range(len(seq)), cuts):
            block = [seq[i] for i in subset]
            if len(block) < 2 or sum(len(k["marks"]) for k in block) < 4:
                cause = "fragment"
            else:
                s = evidence.stats(block)
                if not s or s["pulse_count"] < 4:
                    cause = "insufficient-pulses"
                elif (
                    s["carrier_peak_db"] < 7
                    or s["contrast_db"] < 1.5
                    or s["troughs"] < 0.34
                    or s["on_fraction"] < 0.48
                ):
                    cause = "unsupported-carrier"
                elif s["phase_hz"] > 18 or s["units_mad"] > 0.64:
                    cause = "unsupported-clock"
                else:
                    result.append(
                        dict(
                            keys=block,
                            stats=s,
                            text=text(block),
                            readers="gh",
                            proposal=len(result),
                            decision="supported",
                            witnesses=["gh"] * len(block),
                        )
                    )
                    continue
            why[cause] = why.get(cause, 0) + len(block)
    return result, why


def review(a, b, duration, path):
    if a["id"] != b["id"]:
        raise ValueError("Different blind IDs")
    ident = a["id"]
    verify(a, duration)
    verify(b, duration)

    @lru_cache(maxsize=1)
    def evidence():
        return Evidence(samples(path, ident))

    proposed, why = groups(a, b, duration, evidence)
    data = Witnesses(dict(g=a, h=b), duration, evidence)
    scores = []
    for g in proposed:
        vals = []
        for feat, k in zip(data.group(g), g["keys"], strict=True):
            for tag, row, idx in (("g", a, k["a"]), ("h", b, k["b"])):
                raw = row["chars"][idx]
                feat[tag + "_reader"] = float(raw.get("confidence", float(raw["ok"])))
            feat.update(integrated(evidence().base, k))
            if any(not math.isfinite(v) for v in feat.values()):
                raise ValueError("Invalid confidence evidence")
            vals.append(feat)
        scores.append(vals)
    evidence.cache_clear()
    return dict(id=ident, agreed=proposed, measurements=scores, reasons=why)


def keep(group, probs, limit=LIMIT):
    keys = group["keys"]
    if len(keys) != len(probs):
        raise ValueError("Incomplete proposed group")
    bounds = dict(ambiguous_boundaries(keys))
    for i, (a, b) in enumerate(zip(keys, keys[1:])):
        length = (start(b) - end(a)) / (0.5 * (a["unit"] + b["unit"]))
        if a["votes"] == 1 or (a["space"] and length < 5.15) or (not a["space"] and length > 4.7):
            bounds[i] = "unresolved"
    for live in consecutive(i for i, p in enumerate(probs) if p >= limit):
        for run in split_gaps(live, bounds):
            selected = [keys[i] for i in run]
            s = group["stats"]
            marks = "".join(k["pattern"] for k in selected)
            if len(selected) < 2 or len(marks) < 5 or len(set(marks)) < 2:
                continue
            if len(selected) < 4 and (
                s["carrier_peak_db"] < 13
                or s["contrast_db"] < 4
                or s["troughs"] < 0.58
                or s["phase_hz"] > 8
                or min(probs[i] for i in run) < 0.998
            ):
                continue
            if len(marks) < 12 and all(k["symbol"] in "ETISMH" for k in selected):
                continue
            yield dict(
                group,
                keys=selected,
                text=text(selected),
                confidence=[round(probs[i], 7) for i in run],
                witnesses=["gh"] * len(run),
                unfiltered_group=group["proposal"],
            )


def retained(row, model, limit=LIMIT):
    verified = []
    scores = []
    for g, data in zip(row["agreed"], row["measurements"], strict=True):
        prob = [model.score(k) for k in data]
        scores.append([round(p, 7) for p in prob])
        verified.extend(keep(g, prob, limit))
    return dict(id=row["id"], agreed=verified, scores=scores)


def trial(job):
    path, a, b = job
    return review(a, b, 40, path)


def challenge(work):
    folder = work / "reader-new"
    paths = [work / ("reader-" + s) / "reader-new-reads.jsonl.gz" for s in "gh"]
    codes = [digest(p) for p in paths]
    if len(set(codes)) != 2:
        raise ValueError("Identical reader ledgers")
    passes = []
    for path in paths:
        items = {}
        for row, _ in read_pack(path):
            if row["id"] in items:
                raise ValueError("Duplicate ID")
            verify(row, 40)
            items[row["id"]] = row
        passes.append(items)
    if len(passes[0]) != 2 * N or passes[0].keys() != passes[1].keys():
        raise ValueError("Incomplete challenge")
    if codes != [digest(p) for p in paths]:
        raise ValueError("Readers still writing")
    truth = folder / "truth.jsonl"
    n, stamp = (folder / "ready").read_text().split()
    if digest(truth) != stamp or int(n) != 2 * N:
        raise ValueError("Wrong control pack")
    lock = folder / "faint-freeze.json"
    record = dict(passes=codes, controls=stamp)
    if lock.exists() and load_json(lock) != record:
        raise ValueError("Changed frozen readers")
    write(lock, record)
    labels = list(map(json.loads, truth.read_bytes().splitlines()))
    if set(r["id"] for r in labels) != passes[0].keys() or [r["seed"] for r in labels] != list(
        range(FIRST, FIRST + 2 * N)
    ):
        raise ValueError("Control set does not match")
    return folder, passes, labels


def prepare(work, workers):
    folder, passes, labels = challenge(work)
    ledger = folder / "faint-proposals.jsonl.gz"
    tasks = (
        (folder / "audio" / (r["id"] + ".wav"), passes[0][r["id"]], passes[1][r["id"]]) for r in labels
    )
    with compressed(ledger) as f, ProcessPoolExecutor(max_workers=workers) as pool:
        for n, row in enumerate(pool.map(trial, tasks, chunksize=2, buffersize=16), 1):
            write_line(f, row)
            if n % 200 == 0:
                print(n, flush=True)
    write(
        folder / "faint-proposals.json",
        dict(freeze=digest(folder / "faint-freeze.json"), ledger=digest(ledger)),
    )


def proposals(folder, labels):
    ledger = folder / "faint-proposals.jsonl.gz"
    lock = load_json(folder / "faint-proposals.json")
    if digest(ledger) != lock["ledger"] or digest(folder / "faint-freeze.json") != lock["freeze"]:
        raise ValueError("Unsealed proposals")
    for target, row in zip(labels, read_line(ledger), strict=True):
        if target["id"] != row["id"]:
            raise ValueError("Unmatched trial")
        yield target, row


def train(work, path):
    from .corroboration import fit

    folder, _, labels = challenge(work)
    observations = folder / "faint-train.jsonl.gz"
    empty = folder / "faint-empty.jsonl.gz"
    with compressed(empty):
        pass
    with compressed(observations) as f:
        for target, row in proposals(folder, labels):
            if target["seed"] >= DIVIDE:
                break
            for g, features in zip(row["agreed"], row["measurements"], strict=True):
                example = []
                for k, values in zip(g["keys"], features, strict=True):
                    correct = check_copy([k], target["keys"])[0]["verified"] == 1
                    example.append(dict(x=values, ok=int(correct)))
                write_line(f, dict(id=row["id"], seed=target["seed"], keys=example))
    fit(empty, observations, path)
    write(
        folder / "faint-model.json",
        dict(
            training=digest(observations),
            veto=digest(path),
            limit=LIMIT,
            review=digest(Path(__file__)),
            proposals=digest(folder / "faint-proposals.json"),
        ),
    )


def statistics_for(passes, target, row, model, limit):
    result = {}
    for s, reader in zip("gh", passes, strict=True):
        chunks = []
        chars = reader[row["id"]]["chars"]
        indexes = [i for i, k in enumerate(chars) if not valid(k, 40)]
        for indices in consecutive(indexes):
            chunks.append([chars[i] for i in indices])
        result[s] = compare(chunks, target["keys"])
    for label, proposed in (("proposed", row), ("retained", retained(row, model, limit))):
        result[label] = compare([g["keys"] for g in proposed["agreed"]], target["keys"])
    return result


def check(work, path, out):
    folder, passes, labels = challenge(work)
    seal = load_json(folder / "faint-model.json")
    if (
        digest(path) != seal["veto"]
        or digest(folder / "faint-proposals.json") != seal["proposals"]
        or digest(folder / "faint-train.jsonl.gz") != seal["training"]
        or seal["limit"] != LIMIT
        or digest(Path(__file__)) != seal["review"]
    ):
        raise ValueError("Changed calibration or analysis")
    model = Confidence(load_json(path))
    counts = defaultdict(lambda: defaultdict(Counter))
    for target, row in proposals(folder, labels):
        if target["seed"] < DIVIDE:
            continue
        for tag, result in statistics_for(passes, target, row, model, LIMIT).items():
            for group in strata(target):
                counts[tag][group].update(result)
    write(
        out,
        dict(
            measurements=counts,
            first_seed=DIVIDE,
            freeze=load_json(folder / "faint-freeze.json"),
            **seal,
        ),
    )
    for tag, r in counts.items():
        print(
            tag,
            "verified",
            r["keyed"]["verified"],
            r["keyed"]["accepted"],
            "negative",
            r["negative"]["detected"],
            "spacing",
            r["keyed"]["wrong_gap"],
            r["keyed"]["gaps"],
            "weak",
            r["weak"]["verified"],
            r["weak"]["accepted"],
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "check"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--model", type=Path, default=ROOT / "faint-veto.json")
    parser.add_argument("--out", type=Path, default=ROOT / "faint-check.json")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.work, args.workers)
    elif args.action == "fit":
        train(args.work, args.model)
    else:
        check(args.work, args.model, args.out)
