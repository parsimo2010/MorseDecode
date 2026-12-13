"""Per-recording candidate, literal-reference and measurement report."""

import argparse
import csv
import io
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import read_line
from .publish import audit_stages
from .resolve import load_json
from .survey import ROOT, digest

STAGES = ("primary", "deep", "transient", "burst")
KNOWN = {"20261205_231012", "20261205_231402", "20261206_231422", "20261207_002831"}
FIELDS = (
    "clips",
    "keys",
    "characters",
    "snr_known",
    "le_5_db",
    "le_0_db",
    "wpm_known",
    "le_10_wpm",
    "gt_40_wpm",
    "gt_50_wpm",
    "jitter_known",
    "gt_10pct_jitter",
    "weak_irregular",
    "weak_extreme_speed",
    "stronger_neighbour",
)
SPLITS = ("train", "valid", "test", "guard", "original_holdout")


def condition(c):
    m = c["measurements"]
    snr = m.get("snr_250hz_db")
    wpm = m.get("character_wpm")
    jitter = m.get("element_jitter_pct")
    weak = snr is not None and snr <= 5
    erratic = jitter is not None and jitter > 10
    tail = wpm is not None and (wpm <= 10 or wpm > 40)
    return Counter(
        clips=1,
        keys=m["dit_marks"] + m["dah_marks"] - m["element_gaps"],
        characters=len(c["text"]),
        snr_known=int(snr is not None),
        le_5_db=int(weak),
        le_0_db=int(snr is not None and snr <= 0),
        wpm_known=int(wpm is not None),
        le_10_wpm=int(wpm is not None and wpm <= 10),
        gt_40_wpm=int(wpm is not None and wpm > 40),
        gt_50_wpm=int(wpm is not None and wpm > 50),
        jitter_known=int(jitter is not None),
        gt_10pct_jitter=int(erratic),
        weak_irregular=int(weak and erratic),
        weak_extreme_speed=int(weak and tail),
        stronger_neighbour=int("stronger-neighbour" in c["conditions"]),
        samples=c["end_frame"] - c["start_frame"],
    )


def survey_rows(surveys):
    for name in surveys:
        if name == "hdsdr":
            registry = load_json(ROOT / "captures.json")
            stages = {n: load_json(ROOT / (n + "-coverage.json"))["counts"] for n in STAGES}
        else:
            registry = load_json(ROOT / (name + "-captures.json"))
            search = load_json(ROOT / (name + "-coverage.json"))["files"]
        drift_path = ROOT / (name + "-drift-coverage.json")
        drift = load_json(drift_path)["files"] if drift_path.exists() else {}
        if drift and set(drift) != {r["file"] for r in registry}:
            raise ValueError("Drift and original source sets differ")
        for r in registry:
            file = r["file"]
            if name == "hdsdr":
                short = file[6:21]
                group = (
                    "prior partial"
                    if short in KNOWN
                    else ("unused pre-run" if short == "20261207_002720" else "new")
                )
                channels = {n: stages[n][file]["channels"] for n in STAGES}
            else:
                group = name
                channels = {n: search[file].get(n, 0) for n in STAGES}
                if sum(channels.values()) != search[file]["channels"]:
                    raise ValueError("Missing search pass")
            channels["drift"] = drift[file].get("drift", 0) if drift else 0
            if drift and channels["drift"] != drift[file].get("channels", 0):
                raise ValueError("Mixed incremental drift and base stages")
            yield dict(
                source_group=group,
                file=file,
                sha256=r["sha256"],
                seconds=round(r["frames"] / r["rate"], 6),
                candidates=sum(channels.values()),
                **channels,
            )


def report(surveys, extensions, path):
    rows = {r["sha256"]: r for r in survey_rows(surveys)}
    grouped = defaultdict(Counter)
    withheld = {}
    audit = ROOT / audit_stages(extensions)[-1] / "withhold.json"
    if audit.exists():
        withheld = {c["id"]: c for c in load_json(audit)["clips"] if c["part"] in extensions}
    for name in extensions:
        prefix = ROOT / "accepted" / name
        lock = load_json(prefix.with_name(name + "-lock.json"))
        catalog = prefix.with_name(name + "-catalog.jsonl.gz")
        if digest(catalog) != lock["catalog"]:
            raise ValueError("Unlocked part")
        counts = Counter()
        for r in read_line(catalog):
            ch = r["channel"]
            src = ch["capture_sha256"]
            if src not in rows or ch["split"] not in SPLITS:
                raise ValueError("Unknown source")
            for c in r["clips"]:
                metrics = condition(c)
                metrics[ch["split"]] = 1
                rejected = withheld.pop(c["id"], None)
                if rejected is None:
                    grouped[src].update(metrics)
                elif rejected["pcm_sha256"] != c["pcm_sha256"] or rejected["text"] != c["text"]:
                    raise ValueError("Spot check and recording ledger disagree")
                counts.update(metrics)
        for k, j in (("keys", "accepted_keys"), ("clips", "clips"), ("samples", "frames")):
            if counts[k] != sum(r[j] for r in lock["split"].values()):
                raise ValueError((k, counts[k], name))
    if withheld:
        raise ValueError("Unmatched spot check exclusions")
    lines = io.StringIO(newline="")
    writer = csv.DictWriter(
        lines,
        [*next(iter(rows.values())).keys(), *FIELDS, *SPLITS, "channel_seconds"],
        lineterminator="\n",
    )
    writer.writeheader()
    total = defaultdict(Counter)
    for key, r in rows.items():
        count = grouped[key]
        writer.writerow(
            dict(
                **r,
                **{k: count[k] for k in (*FIELDS, *SPLITS)},
                channel_seconds=round(count["samples"] / 8000, 6),
            )
        )
        for label in (r["source_group"], "all"):
            total[label].update(count)
            total[label].update(files=1, seconds=r["seconds"], candidates=r["candidates"])
    path.write_bytes(lines.getvalue().encode())
    for group, counts in total.items():
        print(
            group,
            *[
                counts[k]
                for k in (
                    "files",
                    "seconds",
                    "candidates",
                    "clips",
                    "keys",
                    "le_5_db",
                    "le_0_db",
                    "le_10_wpm",
                    "gt_40_wpm",
                    "gt_50_wpm",
                    "gt_10pct_jitter",
                )
            ],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", nargs="+", default=["hdsdr", "legacy", "public", "noise"])
    parser.add_argument("--parts", nargs="+", default=["hdsdr", "historical"])
    parser.add_argument("--out", type=Path, default=ROOT / "recording-summary.csv")
    opts = parser.parse_args()
    report(opts.sources, opts.parts, opts.out)
