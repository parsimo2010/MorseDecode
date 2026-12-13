"""Physical features for assessing additional independently witnessed Morse symbols.

This layer may abstain. It cannot propose a symbol, infer text or modify a reader's edges.
"""

import argparse
import json
import math
import statistics
from bisect import bisect_left
from collections import Counter
from functools import cached_property
from pathlib import Path

import numpy as np

from .adjudicate import check_copy
from .consensus import Evidence, end, samples, start, valid
from .coverage import compressed, read_line, write_line
from .pair_reads import read_pack, verify
from .read_audit import compare, strata
from .resolve import ambiguous_boundaries, consecutive, load_json, split_gaps
from .supplement import intersects, same_key
from .survey import ROOT, digest


def span(x):
    return max(x) - min(x) if x else 0


def at(y, a, b):
    a, b = max(round(a * 1000), 0), min(round(b * 1000), len(y))
    return y[a:b] if b > a else y[:0]


def level(z):
    return float(np.mean(abs(z) ** 2)) if len(z) else 0


def db(n, d):
    return float(10 * math.log10((n + 1.0e-12) / (d + 1.0e-12)))


def coherent(z):
    return float(abs(np.mean(z)) ** 2 / (level(z) + 1e-12)) if len(z) else 0


def pulse_features(y, k):
    u = k["unit"]
    powers = []
    coherence = []
    valleys = []
    centres = []
    floors = []
    for (a, b), symbol in zip(k["marks"], k["pattern"], strict=True):
        trim = min(0.17 * u, 0.18 * (b - a))
        on = at(y, a + trim, b - trim)
        if not len(on):
            raise ValueError("Empty keying interval")
        level_on = level(on)
        powers.append(level_on)
        coherence.append(coherent(on))
        centres.append(np.mean(on))
        vals = []
        for left, right in ((a - 0.80 * u, a - 0.25 * u), (b + 0.25 * u, b + 0.80 * u)):
            off = at(y, left, right)
            if len(off):
                vals.append(level(off))
        if vals:
            valleys.append(db(level_on, max(vals)))
            floors.append(min(vals))
    ref = statistics.median(floors) if floors else 0
    pre = at(y, start(k) - 1.99 * u, start(k) - 0.5 * u)
    post = at(y, end(k) + 0.5 * u, end(k) + 1.99 * u)
    low = min(powers)
    mid = statistics.median(powers)
    return dict(
        valley=min(valleys, default=-20),
        median_valley=statistics.median(valleys) if valleys else -20,
        fade=db(low, max(powers)),
        low=db(low, ref),
        level=db(mid, ref),
        tone=min(coherence),
        tone_median=statistics.median(coherence),
        coherent=coherent(np.asarray(centres)),
        pre=db(mid, level(pre)),
        post=db(mid, level(post)),
        pre_key=db(mid, abs(np.mean(pre)) ** 2) if len(pre) else -20,
        post_key=db(mid, abs(np.mean(post)) ** 2) if len(post) else -20,
    )


class Witnesses:
    def __init__(self, passes, duration, source):
        self.passes = passes
        self.duration = duration
        self.source = source
        self.timed = {}
        for letter, row in self.passes.items():
            keys = sorted(
                (
                    k
                    for k in row["chars"]
                    if k["marks"]
                    and k.get("hz")
                    and k.get("unit")
                    and abs(k["hz"] - 700) < 16
                    and k["unit"] > 0
                ),
                key=start,
            )
            self.timed[letter] = keys, [start(k) for k in keys]

    @cached_property
    def evidence(self):
        return self.source()

    def describe(self, k):
        d = {}
        certain = plausible = conflicts = overlap = 0
        units = []
        hz = []
        widths = []
        edges = []
        d["space_yes"] = 0
        d["space_no"] = 0
        for l, (keys, times) in self.timed.items():
            j = bisect_left(times, start(k) - 0.08)
            choices = keys[max(0, j - 3) : bisect_left(times, end(k))]
            rivals = [r for r in choices if intersects(r, k)]
            same = [r for r in rivals if same_key(k, r)]
            d[l + "_ok"] = d[l + "_proposal"] = d[l + "_conflict"] = 0
            d[l + "_score"] = 0
            if same:
                valid_keys = [r for r in same if not valid(r, self.duration)]
                best = min(
                    valid_keys or same, key=lambda r: abs(start(k) - start(r)) + abs(end(k) - end(r))
                )
                d[l + "_score"] = best.get("score", best.get("q", float(best["ok"])))
                d[l + "_proposal"] = 1
                plausible += 1
                if valid_keys:
                    certain += 1
                    d[l + "_ok"] = 1
                    d["space_yes" if best["space"] else "space_no"] += 1
                units.append(best["unit"])
                hz.append(best["hz"])
                widths.append(end(best) - start(best))
                edges.append(
                    max(abs(a - b) for u, v in zip(k["marks"], best["marks"]) for a, b in zip(u, v))
                )
            elif rivals:
                overlap += 1
                if any(not valid(r, self.duration) for r in rivals):
                    conflicts += 1
                    d[l + "_conflict"] = 1
        u = k["unit"]
        widths_norm = [
            (b - a) / u / (3 if s == "-" else 1)
            for (a, b), s in zip(k["marks"], k["pattern"], strict=True)
        ]
        gaps = [(y[0] - x[1]) / u for x, y in zip(k["marks"], k["marks"][1:])]
        d.update(
            certain=certain,
            plausible=plausible,
            conflicts=conflicts,
            overlap=overlap,
            clock_span=span(units) / u,
            carrier_span=span(hz),
            duration_span=span(widths) / u,
            disagreement=max(edges, default=0) / u,
            pulse_spread=span(widths_norm),
            weight=max(abs(math.log(max(v, 0.01))) for v in widths_norm),
            gap_spread=span(gaps),
            gap_max=max([abs(math.log(max(x, 0.01))) for x in gaps] + [0]),
            delta=k["delta"] / u,
            duration=(end(k) - start(k)) / u,
            pulses=len(k["marks"]),
            unit_s=u,
            offset=abs(k["hz"] - 700),
            distance=min(start(k), self.duration - end(k)) / u,
        )
        d.update(pulse_features(self.evidence.envelope(k["hz"], u), k))
        return d

    def group(self, g):
        stats = g["stats"]
        shared = {
            key: stats[key]
            for key in (
                "contrast_db",
                "carrier_peak_db",
                "units_mad",
                "phase_hz",
                "pulse_count",
                "troughs",
                "on_fraction",
            )
        }
        features = [self.describe(k) for k in g["keys"]]
        for i, (d, k) in enumerate(zip(features, g["keys"], strict=True)):
            neis = features[max(0, i - 2) : i] + features[i + 1 : i + 3]
            yield dict(
                **d,
                **shared,
                neighbours=min((r["certain"] for r in neis), default=0),
                near_conflicts=sum(r["conflicts"] for r in neis),
                near_valley=min((r["valley"] for r in neis), default=-20),
                first=int(i == 0),
                last=int(i + 1 == len(features)),
                length=len(features),
                up=(start(g["keys"][i + 1]) - end(k)) / k["unit"] if i + 1 < len(features) else -1,
                preceding=(start(k) - end(g["keys"][i - 1])) / k["unit"] if i else -1,
            )


def examples(row, passes, ref, folder):
    ident = row["id"]
    data = Witnesses(passes, 40, lambda: Evidence(samples(folder / (ident + ".wav"), ident)))
    for origin, groups in (("initial", row["pairs"]["ab"]["agreed"]), ("extra", row["agreed"])):
        for g in groups:
            measures = []
            for d, k in zip(data.group(g), g["keys"], strict=True):
                stats = check_copy([k], ref["keys"])[0]
                measures.append(dict(x=d, ok=int(stats["verified"] == 1)))
            yield dict(
                id=ident,
                origin=origin,
                keys=measures,
                seed=ref.get("seed", 0),
                style=ref.get("style", "primary"),
                snr=ref.get("snr", 0),
            )


def primary(folder, dest):
    from .adjudicate import open_db
    from .pair_reads import lookup

    a = open_db(folder / "frozen.sqlite3")
    b = open_db(folder / "frozen-cd.sqlite3")
    with (folder / "controls.jsonl").open("rb") as f:
        refs = {r["id"]: r for r in map(json.loads, f)}
    with compressed(dest) as out:
        for row in read_line(folder / "supplement-controls.jsonl.gz"):
            ident = row["id"]
            _, p, q = lookup(a, ident)
            _, r, s = lookup(b, ident)
            for g in examples(row, dict(a=p, b=q, c=r, d=s), refs[ident], folder / "blind/audio"):
                write_line(out, g)
    a.close()
    b.close()


def extra_controls(folder, readers):
    """Match all frozen anonymous passes before revealing the new simulated labels."""
    from functools import lru_cache
    from itertools import combinations

    from .consensus import examine
    from .supplement import extend

    files = [readers / ("reader-" + l) / (folder.name + "-reads.jsonl.gz") for l in "abcd"]
    checks = [digest(f) for f in files]
    if len(set(checks)) != 4:
        raise ValueError("Repeated blind copy")
    copies = []
    for path in files:
        pack = {}
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in pack:
                raise ValueError("Duplicate ID")
            pack[row["id"]] = row
        copies.append(pack)
    truth = folder / "truth.jsonl"
    n, code = (folder / "ready").read_text().split()
    if digest(truth) != code:
        raise ValueError("Control set changed")
    with truth.open("rb") as f:
        refs = {r["id"]: r for r in map(json.loads, f)}
    if len(refs) != int(n) or any(set(p) != set(refs) for p in copies):
        raise ValueError("Missing responses")
    with (
        compressed(folder / "calibration.jsonl.gz") as out,
        compressed(folder / "proposals.jsonl.gz") as proposals,
    ):
        for j, (ident, ref) in enumerate(refs.items(), 1):
            path = folder / "audio" / (ident + ".wav")
            passes = dict(zip("abcd", (p[ident] for p in copies), strict=True))

            @lru_cache(maxsize=1)
            def waveform():
                return Evidence(samples(path, ident))

            pairs = {
                a + b: examine(passes[a], passes[b], 40, path, signal=waveform)
                for a, b in combinations(passes, 2)
            }
            groups, why = extend(pairs)
            row = dict(id=ident, pairs=pairs, agreed=groups, exclusions=why)
            write_line(proposals, row)
            for r in examples(row, passes, ref, folder / "audio"):
                write_line(out, r)
            if j % 200 == 0:
                print(j, flush=True)
    (folder / "review.json").write_bytes(
        (
            json.dumps(
                dict(
                    controls=code,
                    proposals=digest(folder / "proposals.jsonl.gz"),
                    measurements=digest(folder / "calibration.jsonl.gz"),
                    reads=checks,
                ),
                indent=2,
            )
            + "\n"
        ).encode()
    )


class Confidence:
    """A veto on provisional marks. Uses numerical acoustic and agreement evidence only."""

    def __init__(self, model):
        self.columns = model["features"]
        self.intercept = model["intercept"]
        self.trees = model["trees"]

    def score(self, data):
        values = [data[col] for col in self.columns]
        s = self.intercept
        for tree in self.trees:
            node = tree[0]
            while len(node) > 1:
                col, threshold, left, right = node
                node = tree[left if values[col] <= threshold else right]
            s += node[0]
        return 1 / (1 + math.exp(-s))


def fit(old, new, destination, validation_first=796359):
    """Use independent random signal generation for calibration and final checks."""
    import sklearn
    from sklearn.ensemble import HistGradientBoostingClassifier

    xx = []
    labels = []
    keys = []
    for path in (old, new):
        for g in read_line(path):
            if g["seed"] >= validation_first:
                continue
            for key in g["keys"]:
                if not keys:
                    keys = sorted(key["x"])
                xx.append([key["x"][k] for k in keys])
                labels.append(key["ok"])
    arr = np.array(xx, dtype=float)
    if not np.isfinite(arr).all():
        raise ValueError("Missing feature")
    params = dict(
        max_leaf_nodes=9,
        max_iter=140,
        learning_rate=0.08,
        random_state=224,
        early_stopping=False,
        l2_regularization=0.6,
    )
    model = HistGradientBoostingClassifier(**params).fit(arr, labels)
    trees = []
    for (tree,) in model._predictors:
        nodes = []
        for n in tree.nodes:
            if n["is_leaf"]:
                nodes.append([float(n["value"])])
            else:
                nodes.append(
                    [int(n["feature_idx"]), float(n["num_threshold"]), int(n["left"]), int(n["right"])]
                )
        trees.append(nodes)
    manifest = dict(
        features=keys,
        version=sklearn.__version__,
        samples=len(xx),
        positives=sum(labels),
        parameters=params,
        measurements=[digest(old), digest(new)],
        validation_first=validation_first,
        intercept=float(model._baseline_prediction[0, 0]),
        trees=trees,
    )
    check = Confidence(manifest)
    truth = model.predict_proba(arr)[:, 1]
    delta = max(
        abs(check.score(dict(zip(keys, x, strict=True))) - t) for x, t in zip(arr, truth, strict=True)
    )
    if delta > 1e-12:
        raise ValueError("Export failed")
    destination.write_bytes((json.dumps(manifest, separators=(",", ":")) + "\n").encode())
    print(len(xx), sum(labels), delta, digest(destination))


def veto(group, probabilities, limit):
    """Keep continuous groups. Dropping a key always interrupts the reference."""
    from .consensus import text

    if len(probabilities) != len(group["keys"]):
        raise ValueError("Missing validation probability")
    keys = group["keys"]
    passed = [j for j, score in enumerate(probabilities) if score >= limit]
    gaps = dict(ambiguous_boundaries(keys))
    for i, (k, n) in enumerate(zip(keys, keys[1:])):
        space = (start(n) - end(k)) / (0.5 * (k["unit"] + n["unit"]))
        if (k["space"] and space < 4.9) or (not k["space"] and space > 5.1):
            gaps[i] = "unclear-local-spacing"
    for block in consecutive(passed):
        for indices in split_gaps(block, gaps):
            subset = [keys[i] for i in indices]
            if len(subset) < 2 or sum(len(k["marks"]) for k in subset) < 4:
                continue
            if len(subset) <= 3 and (
                group["stats"]["contrast_db"] < 7
                or group["stats"]["carrier_peak_db"] < 13
                or group["stats"]["troughs"] < 0.70
                or group["stats"]["phase_hz"] > 6.5
            ):
                continue
            if len(subset) < 4 and all(k["symbol"] in "ETISMH" for k in subset):
                continue
            entry = dict(
                group,
                keys=subset,
                text=text(subset),
                confidence=[round(probabilities[i], 6) for i in indices],
            )
            if "witnesses" in group:
                entry["witnesses"] = [group["witnesses"][i] for i in indices]
            yield entry


def evaluate(folder, model, limit):
    """Score the separate challenge after locking the filter and cutoff."""
    from collections import defaultdict

    confidence = Confidence(load_json(model))
    ref = folder / "truth.jsonl"
    meta = load_json(folder / "review.json")
    for filename, k in (
        ("truth.jsonl", "controls"),
        ("calibration.jsonl.gz", "measurements"),
        ("proposals.jsonl.gz", "proposals"),
    ):
        if digest(folder / filename) != meta[k]:
            raise ValueError("Changed challenge")
    if digest(folder / "calibration.jsonl.gz") != load_json(model)["measurements"][1]:
        raise ValueError("Wrong validation data")
    features = iter(read_line(folder / "calibration.jsonl.gz"))
    counts = defaultdict(lambda: defaultdict(Counter))
    with ref.open("rb") as f:
        for target, row in zip(
            map(json.loads, f), read_line(folder / "proposals.jsonl.gz"), strict=True
        ):
            if target["id"] != row["id"]:
                raise ValueError("Challenge out of order")
            base = row["pairs"]["ab"]["agreed"]
            proposed = row["agreed"]
            selected = []
            for label, groups in (("initial", base), ("extra", proposed)):
                for g in groups:
                    measures = next(features)
                    if (
                        measures["id"] != target["id"]
                        or measures["origin"] != label
                        or measures["seed"] != target["seed"]
                    ):
                        raise ValueError("Measurements out of order")
                    if target["seed"] >= 796359 and label == "extra":
                        probabilities = [confidence.score(k["x"]) for k in measures["keys"]]
                        selected.extend(veto(g, probabilities, limit))
            if target["seed"] < 796359:
                continue
            for label, groups in (
                ("initial", base),
                ("proposed", proposed),
                ("retained", selected),
                ("together", base + selected),
            ):
                stats = compare([g["keys"] for g in groups], target["keys"])
                for key in strata(target):
                    counts[label][key].update(stats)
                counts[label]["width:" + str(target["width"])].update(stats)
    if next(features, None) is not None:
        raise ValueError("Trailing measurements")
    for label, r in counts.items():
        print(label, dict(r["keyed"]), dict(r["negative"]), flush=True)
    return dict(first_seed=796359, model=digest(model), limit=limit, measurements=counts, inputs=meta)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["new", "primary", "fit", "verify"])
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--model", type=Path, default=ROOT / "veto.json")
    p.add_argument("--limit", type=float, default=0.99)
    args = p.parse_args()
    old = args.work / "calibration.jsonl.gz"
    folder = args.work / "reader-new"
    if args.mode == "new":
        extra_controls(folder, args.work)
    elif args.mode == "primary":
        primary(args.work, old)
    elif args.mode == "fit":
        fit(old, folder / "calibration.jsonl.gz", args.model)
    else:
        report = evaluate(folder, args.model, args.limit)
        (ROOT / "veto-check.json").write_bytes(
            (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
        )


if __name__ == "__main__":
    main()
