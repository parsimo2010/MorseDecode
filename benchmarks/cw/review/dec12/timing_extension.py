"""Recover more shared copy from the frozen O and P readers.

Train with four additional challenges, compare cutoffs on a fifth, freeze one
operating point and perform a single check on a sixth. Synthetic labels never
supply features. No words or symbol identities enter either classifier.
"""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import timing_review as original
from .adjudicate import check_copy
from .consensus import text
from .coverage import compressed, write_line
from .pair_reads import read_pack, verify
from .publish import write
from .read_audit import compare, strata
from .resolve import consecutive, load_json, split_gaps
from .survey import ROOT, digest

FIRST = 908351
N = original.N
DEV = FIRST + 4 * N
TEST = FIRST + 5 * N
POINTS = (
    (0.992, 0.990),
    (0.990, 0.985),
    (0.985, 0.980),
    (0.980, 0.980),
    (0.975, 0.975),
    (0.970, 0.970),
    (0.960, 0.960),
    (0.950, 0.950),
    (0.940, 0.940),
    (0.930, 0.930),
    (0.920, 0.920),
    (0.900, 0.900),
    (0.880, 0.880),
    (0.850, 0.850),
)


def challenge(work):
    folder = work / "reader-timing-more"
    paths = [work / ("reader-" + s) / "reader-timing-more-reads.jsonl.gz" for s in "op"]
    checksums = [digest(p) for p in paths]
    if len(set(checksums)) != 2:
        raise ValueError("Duplicate readings")
    n, checksum = (folder / "ready").read_text().split()
    if int(n) != 6 * N:
        raise ValueError("Incomplete challenges")
    # Finish verifying both complete passes before opening any reference.
    ident = set()
    for path in paths:
        current = set()
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in current:
                raise ValueError("Duplicate channels")
            current.add(row["id"])
        if len(current) != 6 * N or (ident and current != ident):
            raise ValueError("Inconsistent challenge counts")
        ident = current
    if [digest(p) for p in paths] != checksums:
        raise ValueError("Changed readings")
    freeze = folder / "timing-freeze.json"
    report = dict(passes=checksums, controls=checksum)
    if freeze.is_file() and load_json(freeze) != report:
        raise ValueError("Readers changed")
    write(freeze, report)
    labels = references(folder)
    if {r["id"] for r in labels} != ident:
        raise ValueError("Wrong control set")
    return folder, paths, labels


def references(folder):
    key = folder / "truth.jsonl"
    if digest(key) != load_json(folder / "timing-freeze.json")["controls"]:
        raise ValueError("Changed labels")
    with key.open("rb") as f:
        labels = list(map(json.loads, f))
    if [r["seed"] for r in labels] != list(range(FIRST, FIRST + 6 * N)):
        raise ValueError("Control sequence changed")
    return labels


def prepare(work, workers):
    folder, paths, labels = challenge(work)
    path = folder / "timing-proposals.jsonl.gz"
    passes = [{r["id"]: r for r, _ in read_pack(p)} for p in paths]
    jobs = (
        (folder / "audio" / (r["id"] + ".wav"), passes[0][r["id"]], passes[1][r["id"]]) for r in labels
    )
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        for n, row in enumerate(pool.map(original.trial, jobs, chunksize=4, buffersize=24), 1):
            write_line(f, row)
            if n % 500 == 0:
                print(n, flush=True)
    write(
        folder / "timing-proposals.json",
        dict(freeze=digest(folder / "timing-freeze.json"), ledger=digest(path)),
    )


def features(values):
    """Use measurements on both sides of a boundary, independent of character identity."""
    for i, v in enumerate(values):
        result = dict(v)
        for direction, j in (("before", i - 1), ("after", i + 1)):
            neighbor = values[j] if 0 <= j < len(values) else None
            for name in (
                "o_trust",
                "p_trust",
                "o_ratio",
                "p_ratio",
                "inner_max",
                "min_margin",
                "pulse_spread",
                "troughs",
                "duration_span",
                "border_min",
                "mark_fading",
                "integrated_low",
                "consistency",
                "coherent",
                "tone",
                "pre_key",
                "post_key",
                "local_margin",
                "gap_margin",
                "separation",
            ):
                result[direction + "_" + name] = neighbor[name] if neighbor else 0.0
        yield result


def labels_for(group, values, truth):
    keys = group["keys"]
    marks = []
    gaps = []
    for i, (k, x) in enumerate(zip(keys, features(values), strict=True)):
        correct = check_copy([k], truth)[0]["verified"] == 1
        marks.append(dict(x=x, ok=int(correct)))
        if i + 1 < len(keys):
            stats = check_copy(keys[i : i + 2], truth)[0]
            if stats["verified"] == 2:
                gaps.append(dict(x=x, ok=int(stats["gaps"] == 1 and not stats["wrong_gap"])))
    return marks, gaps


def training(work):
    for phase, folder, stop in [
        ("base", work / "reader-timing", original.DIVIDE),
        ("new", work / "reader-timing-more", DEV),
    ]:
        if phase == "base":
            labels = list(map(json.loads, (folder / "truth.jsonl").read_bytes().splitlines()))
            if digest(folder / "truth.jsonl") != load_json(folder / "timing-freeze.json")[
                "controls"
            ] or [r["seed"] for r in labels] != list(range(original.FIRST, original.FIRST + 2 * N)):
                raise ValueError("Changed original training controls")
        else:
            labels = references(folder)
        for target, row in original.proposals(folder, labels):
            if target["seed"] >= stop:
                break
            for group, values in zip(row["agreed"], row["measurements"], strict=True):
                yield target, row, labels_for(group, values, target["keys"])


def train(work, model):
    from .corroboration import fit

    folder = work / "reader-timing-more"
    empty = folder / "empty.jsonl.gz"
    with compressed(empty):
        pass
    counts = Counter()
    with compressed(folder / "marks.jsonl.gz") as a, compressed(folder / "gaps.jsonl.gz") as b:
        for target, row, pair in training(work):
            for f, name, data in zip((a, b), ("marks", "gaps"), pair, strict=True):
                write_line(f, dict(id=row["id"], seed=target["seed"], keys=data))
                counts[name] += len(data)
                counts[name + "_correct"] += sum(r["ok"] for r in data)
    models = {}
    for name in ("marks", "gaps"):
        dst = folder / (name + ".json")
        fit(empty, folder / (name + ".jsonl.gz"), dst, validation_first=DEV)
        models[name] = load_json(dst)
    write(model, models)
    print(counts)
    write(folder / "extension-fit.json", dict(model=digest(model), counts=counts, inputs=inputs(work)))


def inputs(work):
    return {
        name: digest(work / name / "timing-proposals.json")
        for name in ("reader-timing", "reader-timing-more")
    } | {name: digest(work / "reader-timing-more" / (name + ".jsonl.gz")) for name in ("marks", "gaps")}


def keep(group, confidence, spaces, limit, gap_limit):
    keys = group["keys"]
    if not len(keys) == len(confidence) == len(spaces):
        raise ValueError("Missing acoustic evidence")
    # A disagreement on the space always breaks the passage.
    cuts = {i for i, k in enumerate(keys[:-1]) if k["votes"] == 1 or spaces[i] < gap_limit}
    for indices in consecutive(i for i, p in enumerate(confidence) if p >= limit):
        for run in split_gaps(indices, cuts):
            written = [keys[i] for i in run]
            pattern = "".join(k["pattern"] for k in written)
            if len(written) < 2 or len(pattern) < 5 or len(set(pattern)) < 2:
                continue
            s = group["stats"]
            # Tighten the error budget on the least contextualized fragments.
            if len(written) < 4 and (
                s["carrier_peak_db"] < 9
                or s["contrast_db"] < 2.3
                or s["troughs"] < 0.48
                or s["phase_hz"] > 12
                or min(confidence[i] for i in run) < max(limit, 0.987)
                or min(spaces[i] for i in run[:-1]) < max(gap_limit, 0.985)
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


def scored(row, classifiers):
    for values in row["measurements"]:
        enriched = list(features(values))
        yield [[model.score(k) for k in enriched] for model in classifiers]


def filter_groups(row, scores, limit, gap_limit):
    return [
        out
        for g, pair in zip(row["agreed"], scores, strict=True)
        for out in keep(g, *pair, limit, gap_limit)
    ]


def retained(row, models):
    classifiers, point = models
    scores = list(scored(row, classifiers))
    kept = filter_groups(row, scores, *point)
    return dict(
        id=row["id"],
        agreed=kept,
        scores=[[[round(p, 7) for p in seq] for seq in probs] for probs in scores],
    )


def methods():
    return {
        n: digest(ROOT / (n + ".py"))
        for n in (
            "timing_extension",
            "timing_review",
            "faint_review",
            "corroboration",
            "consensus",
            "pair_reads",
            "resolve",
            "adjudicate",
            "read_audit",
        )
    }


def eligible(counts):
    k = counts["keyed"]
    return (
        k["accepted"]
        and k["gaps"]
        and k["verified"] >= 0.996 * k["accepted"]
        and k["wrong_gap"] <= 0.005 * k["gaps"]
        and not k["unread_between"]
        and not counts["negative"]["detected"]
    )


def rank(counts):
    # Count verified characters, emphasizing weak and irregular groups.
    return (
        counts["keyed"]["verified"]
        + 4 * counts["weak"]["verified"]
        + sum(counts["timing:" + s]["verified"] for s in ("hesitation", "erratic", "bug", "swing"))
    )


def evaluate(work, model, dev, out):
    folder = work / "reader-timing-more"
    labels = references(folder)
    fit = load_json(folder / "extension-fit.json")
    if fit["model"] != digest(model) or fit["inputs"] != inputs(work):
        raise ValueError("Changed fit")
    lock = folder / "extension-choice.json"
    fixed = dict(
        methods=methods(), veto=digest(model), freeze=load_json(folder / "timing-freeze.json"), fit=fit
    )
    if dev:
        first = DEV
        points = {str(i): point for i, point in enumerate(POINTS)}
    else:
        selected = load_json(lock)
        if selected["fixed"] != fixed or selected["development"] != digest(
            ROOT / "timing-development.json"
        ):
            raise ValueError("Changed selection")
        first = TEST
        points = {"retained": selected["point"]}
    classifiers = original.load_models(load_json(model))
    baseline = original.load_models(load_json(ROOT / "timing-veto.json"))
    totals = defaultdict(lambda: defaultdict(Counter))
    for target, row in original.proposals(folder, labels):
        if target["seed"] < first:
            continue
        if target["seed"] >= first + N:
            break
        scores = list(scored(row, classifiers))
        stages = {"proposed": row["agreed"], "previous": original.retained(row, baseline)["agreed"]}
        for tag, point in points.items():
            stages[tag] = filter_groups(row, scores, *point)
        for tag, items in stages.items():
            stats = compare([g["keys"] for g in items], target["keys"])
            for key in strata(target):
                totals[tag][key].update(stats)
    if any(r["total"]["windows"] != N or r["negative"]["windows"] != 225 for r in totals.values()):
        raise ValueError("Incomplete audit")
    for tag, r in totals.items():
        k = r["keyed"]
        print(
            tag,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            k["unread_between"],
            r["negative"]["detected"],
            r["weak"]["verified"],
            r["timing:hesitation"]["verified"],
            r["timing:erratic"]["verified"],
            "ok" if eligible(r) else "reject",
        )
    if dev:
        options = [k for k in points if eligible(totals[k])]
        if not options:
            raise ValueError("No feasible point")
        chosen = max(options, key=lambda k: rank(totals[k]))
        write(out, dict(**fixed, first_seed=first, points=points, choice=chosen, measurements=totals))
        decision = dict(fixed=fixed, point=list(points[chosen]), development=digest(out))
        if lock.is_file() and load_json(lock) != decision:
            raise ValueError("Development choice has changed")
        write(lock, decision)
        print("choice", chosen, points[chosen])
    else:
        write(
            out,
            dict(
                **fixed,
                first_seed=first,
                limit=selected["point"][0],
                gap_limit=selected["point"][1],
                development=selected["development"],
                measurements=totals,
            ),
        )


def verified_model(path, check):
    data = load_json(check)
    dev = ROOT / "timing-development.json"
    choice = load_json(dev)
    point = [data["limit"], data["gap_limit"]]
    if (
        data["veto"] != digest(path)
        or data["methods"] != methods()
        or data["first_seed"] != TEST
        or data["development"] != digest(dev)
        or choice["points"][choice["choice"]] != point
    ):
        raise ValueError("Changed validation, selection, processing or model")
    return dict(models=load_json(path), point=point)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "dev", "check"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    model = ROOT / "timing-expanded-veto.json"
    if args.action == "prepare":
        prepare(args.work, args.workers)
    elif args.action == "fit":
        train(args.work, model)
    elif args.action == "dev":
        evaluate(args.work, model, True, ROOT / "timing-development.json")
    else:
        evaluate(args.work, model, False, ROOT / "timing-expanded-check.json")
