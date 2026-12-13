"""Check all published survey marks against prior copies on the measured source clock."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import read_line
from .publish import write
from .resolve import Timeline, history, load_json, stamps
from .survey import ROOT, digest


def audit(previous, folders):
    prior = history(previous)
    timelines = {}
    report = {}
    for f in folders:
        selection = load_json(f / "summary.json")
        path = f / "choices.jsonl.gz"
        if digest(path) != selection["choices"]:
            raise ValueError("Changed reviewed marks")
        by_source = defaultdict(Counter)
        for record in read_line(path):
            key = record["channel"]["source"]
            if key not in timelines:
                timelines[key] = Timeline(prior.get(key, ()))
            track = timelines[key]
            timed = stamps(dict(ref=record["id"], channel=record["channel"], group=record))
            old = track.exclusions(timed)
            # Only the one-carrier test should be invariant to the order of
            # discrete image checks and fragments across neighboring channels.
            collision = [r for r in old.values() if r[0] != "simultaneous-image"]
            if collision:
                raise ValueError(
                    "Duplicate or disputed prior key in " + record["id"] + str(collision[0])
                )
            by_source[key].update(clips=1, keys=len(timed), images=len(old))
            for entry in timed:
                track.insert(entry)
        total = sum(by_source.values(), Counter())
        for k, n in (("clips", "clips"), ("keys", "accepted_keys")):
            if total[k] != sum(r.get(n, 0) for r in selection["decisions"].values()):
                raise ValueError("Incomplete audit")
        report[f.name] = dict(choices=selection["choices"], counts=total, by_source=by_source)
        print(f.name, total, flush=True)
    return dict(previous=digest(previous), checks=report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folders", type=Path, nargs="+")
    p.add_argument("--previous", type=Path, required=True)
    p.add_argument("--out", type=Path, default=ROOT / "accepted/overlap-audit.json")
    args = p.parse_args()
    write(args.out, audit(args.previous, args.folders))
