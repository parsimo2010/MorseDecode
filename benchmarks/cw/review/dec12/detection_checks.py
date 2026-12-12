"""Archive reproducible RF discovery outcomes. A hit is a candidate within 10 Hz, before review."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import compressed, write_line
from .survey import ROOT, digest


def comparisons(rows):
    totals = defaultdict(lambda: defaultdict(Counter))
    for row in rows:
        group = row["mode"]
        metrics = {
            "count": 1,
            "primary": row["primary"],
            "primary_deep": row["second"],
            "primary_deep_transient": row["third"],
            "all_four": row["fourth"],
        }
        for label in ["combined", "snr", "seconds", "wpm", "style", "jitter"]:
            if label == "combined":
                totals[group]["total"].update(metrics)
            elif label in row:
                totals[group][label + "=" + str(row[label])].update(metrics)
        totals[group][f"{row['seconds']}s/{row['snr']}dB"].update(metrics)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--regular", type=Path, required=True)
    parser.add_argument("--irregular", type=Path, required=True)
    parser.add_argument("--prior", type=Path, required=True)
    args = parser.parse_args()
    previous = [json.loads(p) for p in args.prior.read_bytes().splitlines()]
    uneven = [json.loads(p) for p in args.irregular.read_bytes().splitlines()]
    rows = []
    regular = [json.loads(p) for p in args.regular.read_bytes().splitlines()]
    if len(previous) != 672 or len(uneven) != 672 or len(regular) != 2016:
        raise ValueError("Incomplete control set")
    for r in regular:
        r["second"] = r.pop("detected")
        r["third"] = r.pop("all_passes")
        r["fourth"] = r["third"] or r["burst"] >= 0.95
        rows.append(r)
    for new, old in zip(uneven, previous):
        if any(new[k] != v for k, v in old.items()):
            raise ValueError("Irregular controls changed")
        new.pop("keys")
        new["second"] = new.pop("both")
        new["third"] = new.pop("all")
        new["fourth"] = new.pop("four")
        rows.append(dict(new, mode="irregular"))
    for row in rows:
        hits = [row[k] for k in ("primary", "second", "third", "fourth")]
        if sorted(hits) != hits:
            raise ValueError("Later survey lost a previous hit")
    path = ROOT / "detection-controls.jsonl.gz"
    with compressed(path) as dst:
        for r in rows:
            write_line(dst, r)
    report = dict(
        archive=digest(path),
        fourth_threshold=0.95,
        tolerance_hz=10,
        threshold_grid=[q / 100 for q in range(65, 121, 5)],
        results=comparisons(rows),
    )
    (ROOT / "detection-results.json").write_bytes(
        (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    )
    for mode, summary in report["results"].items():
        print(mode, dict(summary["total"]), dict(summary["snr=-11"]), dict(summary["snr=-8"]))


if __name__ == "__main__":
    main()
