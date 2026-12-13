"""Verify independent literal copies with variable clock, weighting and gaps.

Use identical physical tests on controls and field WAVs. Freeze both readers
before the coordinator opens the simulated truth. A timing model can only
remove independently aligned letters or cut their connecting gaps.
"""

import argparse
import json
import math
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from statistics import median

from .adjudicate import check_copy
from .consensus import Evidence, end, samples, start, text, valid
from .corroboration import Confidence, Witnesses, span
from .coverage import compressed, read_line, write_line
from .faint_review import groups, integrated
from .pair_reads import read_pack, verify
from .publish import write
from .read_audit import compare, strata
from .resolve import consecutive, load_json, split_gaps
from .survey import ROOT, digest

FIRST = 898351
N = 1359
DIVIDE = FIRST + N
LIMIT = 0.992
GAP = 0.990


def tempo(keys, i):
    """Leave the current key out of the rolling mark and gap distributions."""
    key = keys[i]
    u = key["unit"]
    nearby = [
        (j, k)
        for j, k in enumerate(keys)
        if j != i
        and abs(i - j) <= 9
        and abs(start(k) - start(key)) <= 8.5
        and max(u, k["unit"]) < 2 * min(u, k["unit"])
    ]
    pulses = {".": [], "-": []}
    internal = []
    silent = {False: [], True: []}
    for j, k in nearby:
        unit = k["unit"]
        for mod, (a, b) in zip(k["pattern"], k["marks"], strict=True):
            pulses[mod].append((b - a) / unit)
        internal.extend((b[0] - a[1]) / unit for a, b in zip(k["marks"], k["marks"][1:]))
        if j + 1 < len(keys) and k["votes"] != 1:
            silent[k["space"]].append(
                (start(keys[j + 1]) - end(k)) / (0.5 * (unit + keys[j + 1]["unit"]))
            )
    dots = median(pulses["."] or [1.0])
    dashes = median(pulses["-"] or [3.0])
    durations = [(b - a) / u for a, b in key["marks"]]
    gaps = [(b[0] - a[1]) / u for a, b in zip(key["marks"], key["marks"][1:])]
    dot_limit = max((v for v, c in zip(durations, key["pattern"]) if c == "."), default=0.0)
    dash_limit = min((v for v, c in zip(durations, key["pattern"]) if c == "-"), default=8.0)

    def deviation(values, mid):
        return median(abs(v - mid) for v in values) if values else 0.0

    after = 0.0
    neighbour_ratio = 0.0
    neighbour_length = 0
    if i + 1 < len(keys):
        nxt = keys[i + 1]
        after = (start(nxt) - end(key)) / (0.5 * (u + nxt["unit"]))
        neighbour_ratio = nxt["unit"] / u
        neighbour_length = len(nxt["marks"])
    return dict(
        nearest=median(k["unit"] / u for _, k in nearby) if nearby else 1.0,
        left_clock=keys[i - 1]["unit"] / u if i else 0.0,
        next_clock=neighbour_ratio,
        next_marks=neighbour_length,
        local_dot=dots,
        local_dash=dashes,
        local_dot_mad=deviation(pulses["."], dots),
        local_dash_mad=deviation(pulses["-"], dashes),
        clock_change=span([k["unit"] / u for _, k in nearby]),
        local_inner=median(internal or [1.0]),
        local_max_inner=max(internal or [1.0]),
        inner_max=max(gaps, default=0.0),
        inner_min=min(gaps, default=0.0),
        shortest_dash=dash_limit,
        longest_dot=dot_limit,
        min_margin=min(dash_limit - dots, dashes - dot_limit),
        local_margin=min((abs(v - (dots + dashes) / 2) for v in durations)),
        dot_deviation=dot_limit - dots,
        dash_deviation=dash_limit - dashes,
        local_letter=median(silent[False] or [3.0]),
        local_word=median(silent[True] or [7.0]),
        nearby_letters=len(silent[False]),
        nearby_words=len(silent[True]),
        from_letter=after / median(silent[False] or [3.0]),
        from_word=after / median(silent[True] or [7.0]),
        word_vote=key["votes"],
        separation=after,
        gap_margin=abs(after - 5.0),
    )


def review(a, b, duration, path):
    if a["id"] != b["id"]:
        raise ValueError("Different blind recordings")
    ident = a["id"]
    verify(a, duration)
    verify(b, duration)

    @lru_cache(maxsize=1)
    def source():
        return Evidence(samples(path, ident))

    proposals, reasons = groups(a, b, duration, source)
    witnesses = Witnesses(dict(o=a, p=b), duration, source)
    measured = []
    for g in proposals:
        keys = g["keys"]
        g["readers"] = "op"
        g["witnesses"] = ["op"] * len(keys)
        values = []
        for i, (d, k) in enumerate(zip(witnesses.group(g), keys, strict=True)):
            d.update(integrated(source().base, k))
            d.update(tempo(keys, i))
            for tag, row, idx in (("o", a, k["a"]), ("p", b, k["b"])):
                raw = row["chars"][idx]
                d[tag + "_trust"] = float(raw.get("confidence", int(raw["ok"])))
                d[tag + "_ratio"] = raw["unit"] / k["unit"]
                d[tag + "_duration"] = (end(raw) - start(raw)) / k["unit"]
            if not all(math.isfinite(value) for value in d.values()):
                raise ValueError("Invalid timing observations")
            values.append(d)
        measured.append(values)
    source.cache_clear()
    return dict(id=ident, agreed=proposals, measurements=measured, reasons=reasons)


def keep(group, confidence, spaces):
    keys = group["keys"]
    if not len(keys) == len(confidence) == len(spaces):
        raise ValueError("Missing mark or gap evidence")
    cuts = set()
    for i, (a, b) in enumerate(zip(keys, keys[1:])):
        silence = (start(b) - end(a)) / (0.5 * (a["unit"] + b["unit"]))
        if (
            a["votes"] == 1
            or spaces[i] < GAP
            or (a["space"] and silence < 5.1)
            or (not a["space"] and silence > 4.7)
        ):
            cuts.add(i)
    for indices in consecutive(i for i, p in enumerate(confidence) if p >= LIMIT):
        for run in split_gaps(indices, cuts):
            written = [keys[i] for i in run]
            pattern = "".join(k["pattern"] for k in written)
            s = group["stats"]
            if len(written) < 2 or len(pattern) < 5 or len(set(pattern)) < 2:
                continue
            if len(written) < 4 and (
                s["carrier_peak_db"] < 12
                or s["contrast_db"] < 4
                or s["troughs"] < 0.6
                or s["phase_hz"] > 8
                or min(confidence[i] for i in run) < 0.998
            ):
                continue
            yield dict(
                group,
                keys=written,
                text=text(written),
                witnesses=["op"] * len(run),
                confidence=[round(confidence[i], 7) for i in run],
                gap_confidence=[round(spaces[i], 7) for i in run[:-1]],
                unfiltered_group=group["proposal"],
            )


def retained(row, models):
    result = []
    strengths = []
    for g, features in zip(row["agreed"], row["measurements"], strict=True):
        probabilities = [[model.score(k) for k in features] for model in models]
        result.extend(keep(g, *probabilities))
        strengths.append([[round(p, 7) for p in seq] for seq in probabilities])
    return dict(id=row["id"], agreed=result, scores=strengths)


def trial(job):
    path, a, b = job
    return review(a, b, 40, path)


def challenge(work):
    folder = work / "reader-timing"
    paths = [work / ("reader-" + s) / "reader-timing-reads.jsonl.gz" for s in "op"]
    passes = []
    checksums = [digest(p) for p in paths]
    if len(set(checksums)) != 2:
        raise ValueError("Same reading twice")
    for path in paths:
        items = {}
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in items:
                raise ValueError("Duplicate copy")
            items[row["id"]] = row
        passes.append(items)
    if len(passes[0]) != 2 * N or passes[0].keys() != passes[1].keys():
        raise ValueError("Incomplete timing challenge")
    if [digest(p) for p in paths] != checksums:
        raise ValueError("Reading still in progress")
    n, checksum = (folder / "ready").read_text().split()
    freeze = folder / "timing-freeze.json"
    report = dict(passes=checksums, controls=checksum)
    if freeze.is_file() and load_json(freeze) != report:
        raise ValueError("Reader has changed")
    write(freeze, report)
    key = folder / "truth.jsonl"
    if int(n) != 2 * N or digest(key) != checksum:
        raise ValueError("Timing controls differ")
    labels = list(map(json.loads, key.read_bytes().splitlines()))
    if {r["id"] for r in labels} != passes[0].keys() or [r["seed"] for r in labels] != list(
        range(FIRST, FIRST + 2 * N)
    ):
        raise ValueError("Control key does not match")
    return folder, passes, labels


def prepare(work, workers):
    folder, passes, labels = challenge(work)
    path = folder / "timing-proposals.jsonl.gz"
    jobs = (
        (folder / "audio" / (r["id"] + ".wav"), passes[0][r["id"]], passes[1][r["id"]]) for r in labels
    )
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        for n, row in enumerate(pool.map(trial, jobs, chunksize=3, buffersize=24), 1):
            write_line(f, row)
            if n % 200 == 0:
                print(n, flush=True)
    write(
        folder / "timing-proposals.json",
        dict(freeze=digest(folder / "timing-freeze.json"), ledger=digest(path)),
    )


def proposals(folder, labels):
    path = folder / "timing-proposals.jsonl.gz"
    seal = load_json(folder / "timing-proposals.json")
    if digest(path) != seal["ledger"] or digest(folder / "timing-freeze.json") != seal["freeze"]:
        raise ValueError("Timing decisions have changed")
    for target, row in zip(labels, read_line(path), strict=True):
        if target["id"] != row["id"]:
            raise ValueError("Unmatched timing control")
        yield target, row


def references(group, features, truth):
    keys = group["keys"]
    if len(features) != len(keys):
        raise ValueError("Incorrect count of measured keys")
    marks = []
    spaces = []
    for i, (k, values) in enumerate(zip(keys, features)):
        ok = check_copy([k], truth)[0]["verified"] == 1
        marks.append(dict(x=values, ok=int(ok)))
        if i + 1 < len(keys):
            counts = check_copy(keys[i : i + 2], truth)[0]
            clean = counts["verified"] == 2 and counts["gaps"] == 1 and not counts["wrong_gap"]
            spaces.append(dict(x=values, ok=int(clean)))
    return marks, spaces


def sealed(folder, path):
    return dict(
        veto=digest(path),
        limit=LIMIT,
        gap_limit=GAP,
        review=digest(Path(__file__)),
        training={key: digest(folder / ("timing-" + key + ".jsonl.gz")) for key in ("marks", "gaps")},
        proposals=digest(folder / "timing-proposals.json"),
        methods={
            name: digest(ROOT / (name + ".py"))
            for name in ("consensus", "corroboration", "faint_review")
        },
    )


def train(work, path):
    from .corroboration import fit

    folder, _, labels = challenge(work)
    empty = folder / "timing-empty.jsonl.gz"
    with compressed(empty):
        pass
    names = ("marks", "gaps")
    with (
        compressed(folder / "timing-marks.jsonl.gz") as a,
        compressed(folder / "timing-gaps.jsonl.gz") as b,
    ):
        for target, row in proposals(folder, labels):
            if target["seed"] >= DIVIDE:
                break
            for g, features in zip(row["agreed"], row["measurements"], strict=True):
                for f, data in zip((a, b), references(g, features, target["keys"]), strict=True):
                    write_line(f, dict(id=row["id"], seed=target["seed"], keys=data))
    models = {}
    for name in names:
        temp = folder / ("timing-" + name + ".json")
        fit(empty, folder / ("timing-" + name + ".jsonl.gz"), temp, validation_first=DIVIDE)
        models[name] = load_json(temp)
    write(path, models)
    write(folder / "timing-model.json", sealed(folder, path))


def load_models(record):
    return tuple(Confidence(record[name]) for name in ("marks", "gaps"))


def statistics_for(passes, target, row, models):
    for s, reader in zip("op", passes, strict=True):
        chars = reader[row["id"]]["chars"]
        chunks = [
            [chars[i] for i in block]
            for block in consecutive(i for i, k in enumerate(chars) if not valid(k, 40))
        ]
        yield s, compare(chunks, target["keys"])
    for tag, trial in (("proposed", row), ("retained", retained(row, models))):
        yield tag, compare([g["keys"] for g in trial["agreed"]], target["keys"])


def check(work, path, out):
    folder, passes, labels = challenge(work)
    seal = load_json(folder / "timing-model.json")
    if sealed(folder, path) != seal:
        raise ValueError("Timing calibration differs")
    models = load_models(load_json(path))
    counts = defaultdict(lambda: defaultdict(Counter))
    for target, row in proposals(folder, labels):
        if target["seed"] < DIVIDE:
            continue
        for tag, stats in statistics_for(passes, target, row, models):
            for group in strata(target):
                counts[tag][group].update(stats)
    write(
        out,
        dict(
            measurements=counts,
            first_seed=DIVIDE,
            freeze=load_json(folder / "timing-freeze.json"),
            **seal,
        ),
    )
    for tag, r in counts.items():
        k = r["keyed"]
        print(
            tag,
            k["verified"],
            k["accepted"],
            "negative",
            r["negative"]["detected"],
            "spacing",
            k["wrong_gap"],
            k["gaps"],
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
    parser.add_argument("--model", type=Path, default=ROOT / "timing-veto.json")
    parser.add_argument("--out", type=Path, default=ROOT / "timing-check.json")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.work, args.workers)
    elif args.action == "fit":
        train(args.work, args.model)
    else:
        check(args.work, args.model, args.out)
