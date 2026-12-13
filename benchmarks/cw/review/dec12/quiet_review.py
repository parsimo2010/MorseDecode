"""Calibrate independent pairs for weak signals and irregular timing on disjoint controls."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import quiet_features
from . import timing_extension as timing
from .adjudicate import check_copy
from .coverage import compressed, read_line, write_line
from .evidence_package import check
from .pair_reads import read_pack, verify
from .publish import write
from .quiet_features import features
from .read_audit import compare, strata
from .reading_ceiling import breakdown, validated_copies
from .resolve import load_json
from .survey import ROOT, digest
from .timing_review import load_models

N = 1359


@dataclass(frozen=True)
class Study:
    pair: str
    name: str
    start: int
    training_sha: str
    test: int
    test_sha: str

    @property
    def dev(self):
        return self.start + 5 * N

    @property
    def train(self):
        return "reader-" + self.name + "-more"

    @property
    def final(self):
        return "reader-" + self.name

    @property
    def packs(self):
        return {
            self.train: (self.start, 6 * N, self.training_sha),
            self.final: (self.test, 2 * N, self.test_sha),
        }

    def path(self, suffix):
        return ROOT / (self.name + "-" + suffix)

    @property
    def model(self):
        return self.path("veto.json")

    @property
    def development(self):
        return self.path("development.json")

    @property
    def confirmation(self):
        return self.path("check.json")


LOW = Study(
    "yz",
    "quiet",
    961471,
    "3ac1c17d2f656bb50dec7f86789d59b029474017f3afd743528ae932c2c86480",
    928351,
    "ccab36576328c1cbb5beb648c29b32795ad9cbf0808016e38cd881a4ba15aca3",
)
HAND = Study(
    "jk",
    "swing",
    1017221,
    "0e768423fa0f6e06f2f9abb4c2968bb9900f69c70e7cf605675ec3e1b6c35c0b",
    1041392,
    "ef83f81c847a271fc6df33b7a518e9a1ff1da75974c3e911d03be147a71e2934",
)
STUDIES = {s.pair: s for s in (LOW, HAND)}
POINTS = [p for p in timing.POINTS if min(p) >= 0.95]


def methods(cfg):
    return (
        timing.methods()
        | {
            name: digest(ROOT / (name + ".py"))
            for name in (
                "quiet_review",
                "quiet_features",
                "reading_ceiling",
                "reader_controls",
                "independent_copy",
            )
        }
        | {"registration": digest(cfg.path("study.md"))}
    )


def sealed(file, obj):
    if file.exists() and load_json(file) != obj:
        raise ValueError("Previous seal has different inputs or content")
    write(file, obj)


def challenge(cfg, work, name):
    first, count, code = cfg.packs[name]
    ids = set()
    hashes = []
    for side in cfg.pair:
        path = work / ("reader-" + side) / (name + "-reads.jsonl.gz")
        current = set()
        hashes.append(digest(path))
        for row, _ in read_pack(path):
            verify(row, 40)
            if row["id"] in current:
                raise ValueError("Duplicate challenge")
            current.add(row["id"])
        if len(current) != count or ids and ids != current:
            raise ValueError("Wrong control coverage")
        ids = current
    if len(set(hashes)) != 2:
        raise ValueError("Identical readers")
    frozen = dict(passes=hashes, controls=code, count=count, first=first)
    sealed(work / name / f"{cfg.name}-freeze.json", frozen)
    truth, passes = validated_copies(work, name, cfg.pair, frozen)
    if [t["seed"] for t in truth] != list(range(first, first + count)):
        raise ValueError("Challenge sequence changed")
    return truth, passes, frozen


def trial(job):
    pair, path, a, b = job
    return quiet_features.review(a, b, 40, path, pair)


def prepare(cfg, work, workers):
    truth, passes, frozen = challenge(cfg, work, cfg.train)
    root = work / cfg.train
    proposals = root / f"{cfg.name}-proposals.jsonl.gz"
    jobs = (
        (cfg.pair, root / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth
    )
    with compressed(proposals) as f, ProcessPoolExecutor(workers) as pool:
        rows = pool.map(trial, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Changed answer order")
            write_line(f, row)
            if i % 500 == 0:
                print(i, flush=True)
    sealed(
        root / f"{cfg.name}-proposals.json",
        dict(freeze=frozen, ledger=digest(proposals), methods=methods(cfg)),
    )


def records(cfg, work):
    root = work / cfg.train
    item = load_json(root / f"{cfg.name}-proposals.json")
    truth, _, frozen = challenge(cfg, work, cfg.train)
    f = root / f"{cfg.name}-proposals.jsonl.gz"
    check(f, item["ledger"])
    if item["freeze"] != frozen or item["methods"] != methods(cfg):
        raise ValueError("Review inputs changed")
    for t, row in zip(truth, read_line(f), strict=True):
        if row["id"] != t["id"]:
            raise ValueError("Inconsistent challenge order")
        yield t, row


def labels(group, v, truth):
    keys = group["keys"]
    marks = []
    gaps = []
    for i, (k, x) in enumerate(zip(keys, features(v), strict=True)):
        good = check_copy([k], truth)[0]["verified"] == 1
        marks.append(dict(x=x, ok=int(good)))
        if i + 1 < len(keys):
            pair = check_copy(keys[i : i + 2], truth)[0]
            if pair["verified"] == 2:
                gaps.append(dict(x=x, ok=int(pair["gaps"] == 1 and not pair["wrong_gap"])))
    return marks, gaps


def fit(cfg, work):
    from .corroboration import fit as train

    folder = work / cfg.train
    with compressed(folder / "empty.jsonl.gz"):
        pass
    with compressed(folder / "marks.jsonl.gz") as out, compressed(folder / "gaps.jsonl.gz") as boundary:
        for target, row in records(cfg, work):
            if target["seed"] >= cfg.dev:
                break
            for g, v in zip(row["agreed"], row["measurements"], strict=True):
                for f, values in zip((out, boundary), labels(g, v, target["keys"]), strict=True):
                    write_line(f, dict(id=target["id"], seed=target["seed"], keys=values))
    data = {}
    for label in ("marks", "gaps"):
        path = folder / (label + ".json")
        train(folder / "empty.jsonl.gz", folder / (label + ".jsonl.gz"), path, validation_first=cfg.dev)
        data[label] = load_json(path)
        print(label, data[label]["positives"], data[label]["samples"])
    sealed(cfg.model, data)


def scores(row, models):
    for values in row["measurements"]:
        enriched = list(features(values))
        yield [[m.score(x) for x in enriched] for m in models]


def select_groups(cfg, row, ratings, point):
    groups = timing.filter_groups(row, ratings, *point)
    for g in groups:
        if g["readers"] != cfg.pair:
            raise ValueError("Incorrect pair")
        # The earlier physical splitter writes its default pair to each key.
        g["witnesses"] = [cfg.pair] * len(g["keys"])
    return groups


def retained(cfg, row, pair):
    models, point = pair
    ratings = list(scores(row, models))
    groups = select_groups(cfg, row, ratings, point)
    strengths = [[[round(p, 7) for p in seq] for seq in pair] for pair in ratings]
    return dict(id=row["id"], agreed=groups, scores=strengths)


def eligible(counts, dev=False):
    k = counts["keyed"]
    weak = counts["weak"]
    return bool(
        k["accepted"]
        and k["gaps"]
        and k["verified"] >= (0.998 if dev else 0.996) * k["accepted"]
        and k["wrong_gap"] <= (0.0025 if dev else 0.005) * k["gaps"]
        and not k["unread_between"]
        and not counts["negative"]["detected"]
        and (dev or weak["verified"] >= 0.99 * weak["accepted"])
    )


def rank(cfg, counts):
    if cfg == HAND:
        extras = sum(
            counts["timing:" + name]["verified"] for name in ("bug", "hesitation", "swing", "erratic")
        )
        return timing.rank(counts) + 10 * extras
    return timing.rank(counts) + 10 * counts["very-weak"]["verified"]


def choose(cfg, grid):
    choices = [i for i in range(len(grid)) if eligible(grid[i], True)]
    return max(choices, key=lambda i: rank(cfg, grid[i])) if choices else None


def minimum(v):
    return defaultdict(Counter, {name: Counter(r) for name, r in v.items()})


def points():
    return [list(p) for p in POINTS]


def develop(cfg, work):
    root = work / cfg.train
    weights = load_json(cfg.model)
    for label in ("marks", "gaps"):
        if weights[label]["validation_first"] != cfg.dev:
            raise ValueError("Fitted past reserved controls")
        check(root / (label + ".jsonl.gz"), weights[label]["measurements"][1])
    models = load_models(weights)
    grid = [defaultdict(Counter) for _ in POINTS]
    for t, row in records(cfg, work):
        if t["seed"] < cfg.dev:
            continue
        ratings = list(scores(row, models))
        for index, point in enumerate(POINTS):
            groups = select_groups(cfg, row, ratings, point)
            counts = compare([g["keys"] for g in groups], t["keys"])
            for key in strata(t):
                grid[index][key].update(counts)
    if any(r["total"]["windows"] != N or r["negative"]["windows"] != 225 for r in grid):
        raise ValueError("Incomplete calibration")
    choice = choose(cfg, grid)
    result = dict(
        freeze=load_json(root / f"{cfg.name}-proposals.json"),
        first_seed=cfg.dev,
        measurements=grid,
        points=points(),
        veto=digest(cfg.model),
        choice=choice,
    )
    sealed(cfg.development, result)
    for p, v in zip(POINTS, grid, strict=True):
        k = v["keyed"]
        print(
            p,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            v["negative"]["detected"],
            v["weak"]["verified"],
            v["very-weak"]["verified"],
            eligible(v, True),
        )
    print("choice", choice, flush=True)


def settings(cfg):
    result = load_json(cfg.development)
    index = result["choice"]
    if (
        result["veto"] != digest(cfg.model)
        or index is None
        or result["points"] != points()
        or result["first_seed"] != cfg.dev
        or result["freeze"]["methods"] != methods(cfg)
        or choose(cfg, [minimum(v) for v in result["measurements"]]) != index
    ):
        raise ValueError("Changed or rejected development selection")
    return dict(
        veto=digest(cfg.model),
        development=digest(cfg.development),
        first_seed=cfg.test,
        point=list(POINTS[index]),
        methods=methods(cfg),
    )


def confirm(cfg, work, workers):
    spec = settings(cfg)
    truth, passes, frozen = challenge(cfg, work, cfg.final)
    root = work / cfg.final
    model = load_models(load_json(cfg.model)), spec["point"]
    jobs = (
        (cfg.pair, root / "audio" / (t["id"] + ".wav"), *(p[t["id"]] for p in passes)) for t in truth
    )
    path = root / f"{cfg.name}-evidence.jsonl.gz"
    counts = defaultdict(lambda: defaultdict(Counter))
    with compressed(path) as f, ProcessPoolExecutor(workers) as pool:
        rows = pool.map(trial, jobs, chunksize=3, buffersize=24)
        for i, (t, row) in enumerate(zip(truth, rows, strict=True), 1):
            if row["id"] != t["id"]:
                raise ValueError("Wrong challenge order")
            kept = retained(cfg, row, model)
            stages = dict(proposed=row, retained=kept)
            groups = {s: x["agreed"] for s, x in stages.items()}
            for stage, witnesses in groups.items():
                stats = compare([g["keys"] for g in witnesses], t["keys"])
                for tag in strata(t):
                    counts[stage][tag].update(stats)
            stats = breakdown(*(p[t["id"]] for p in passes), t["keys"], groups)
            for tag in strata(t):
                counts["coverage"][tag].update(stats)
            write_line(f, stages)
            if i % 500 == 0:
                print(i, flush=True)
    if any(v["total"]["windows"] != 2 * N or v["negative"]["windows"] != 450 for v in counts.values()):
        raise ValueError("Incomplete check")
    ok = eligible(counts["retained"])
    sealed(
        cfg.confirmation,
        dict(**spec, freeze=frozen, measurements=counts, passed=ok, ledger=digest(path)),
    )
    for name in ("proposed", "retained"):
        v = counts[name]
        k = v["keyed"]
        print(
            name,
            k["verified"],
            k["accepted"],
            k["wrong_gap"],
            k["gaps"],
            k["unread_between"],
            v["negative"]["detected"],
            v["weak"]["verified"],
            v["weak"]["accepted"],
            v["very-weak"]["verified"],
        )
    print("passed", ok)


def verified_model(cfg):
    result = load_json(cfg.confirmation)
    counts = minimum(result["measurements"]["retained"])
    if (
        any(result[k] != v for k, v in settings(cfg).items())
        or not result["passed"]
        or counts["total"]["windows"] != 2 * N
        or counts["negative"]["windows"] != 450
        or not eligible(counts)
        or result["freeze"]["controls"] != cfg.packs[cfg.final][2]
    ):
        raise ValueError("Unconfirmed reader model")
    return load_models(load_json(cfg.model)), result["point"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "fit", "dev", "confirm"))
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--pair", choices=STUDIES, default="yz")
    args = parser.parse_args()
    cfg = STUDIES[args.pair]
    if args.action == "prepare":
        prepare(cfg, args.work, args.workers)
    elif args.action == "fit":
        fit(cfg, args.work)
    elif args.action == "dev":
        develop(cfg, args.work)
    else:
        confirm(cfg, args.work, args.workers)
