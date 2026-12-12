"""Reconstruct locked CW extracts locally from the original survey sources.

Recreate the full channel before slicing to retain its exact normalization.
No retrospective search, predictions, adaptive tuning, or reference repair.
"""

import argparse
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

from ... import benchmark
from .coverage import read_line
from .resolve import load_json
from .survey import ROOT, digest

FINDER = ROOT.parents[3] / ".agents/skills/find-cw/scripts"
sys.path.insert(0, str(FINDER))
import find_cw


def render(x, rec):
    ch = rec["channel"]
    spec, n = find_cw.dsp.fft_block(x)
    if n != ch["fft_seconds"] or rec["frames"] != len(x) // 6:
        raise ValueError("Source duration disagrees with receiver ledger")
    return spec, n


def cut(spec, n, rec, dest):
    ch = rec["channel"]
    if ch["tone_hz"] != 700 or n != ch["fft_seconds"]:
        raise ValueError("Changed receiver grid")
    pcm, _ = find_cw.dsp.render(spec, n, ch["receiver_bin"], rec["frames"], ch["filter_hz"])
    if hashlib.sha256(b"8000/2/" + pcm).hexdigest() != ch["review_id"]:
        raise ValueError("Reconstructed channel differs from the blinded audio " + rec["id"])
    for c in rec["clips"]:
        if not re.fullmatch("r12-[a-f0-9]{20}", c["id"]):
            raise ValueError("Invalid CW clip id")
        data = pcm[2 * c["start_frame"] : 2 * c["end_frame"]]
        if hashlib.sha256(data).hexdigest() != c["pcm_sha256"]:
            raise ValueError("Clip disagrees with its catalog")
        target = dest / benchmark.audio_path(c)
        if not target.exists():
            temp = target.with_suffix(".partial")
            find_cw.dsp.save_wave(temp, data)
            temp.replace(target)
        if benchmark.clip_audio(dest, rec, c) != data:
            raise ValueError("Existing CW clip differs from this source")
    return len(rec["clips"])


def selected(folder, name):
    path = folder / (name + "-catalog.jsonl.gz")
    lock = load_json(folder / (name + "-lock.json"))
    if digest(path) != lock["catalog"]:
        raise ValueError("Changed clip catalog")
    groups = defaultdict(lambda: defaultdict(list))
    for rec in read_line(path):
        ch = rec["channel"]
        source = ch["capture_sha256"]
        key = ch["stream"], ch["slice_center_hz"], *ch["bounds_48k"]
        groups[source][key].append(rec)
    return groups, sum(v["clips"] for v in lock["split"].values())


def restore(name, originals, cache, dest, registry):
    if not re.fullmatch("[a-z0-9-]+", name):
        raise ValueError("Invalid pack name")
    groups, expected = selected(ROOT / "accepted", name)
    (dest / "audio").mkdir(parents=True, exist_ok=True)
    count = 0
    for code, intervals in sorted(groups.items()):
        row = registry[code]
        find_cw.check_registry(row)
        path = originals / row["file"]
        if not path.is_file() or digest(path) != code:
            raise ValueError("Missing or different original " + row["file"])
        find_cw.prepare(path, row, cache)
        allowed = {
            (j[3], j[4], j[9], j[10]): j[11] for j in find_cw.jobs(originals, cache, row, 0.95, False)
        }
        for key, records in sorted(intervals.items()):
            if any(r["channel"]["split"] != allowed[key] for r in records):
                raise ValueError("Invalid split or clock")
            x = find_cw.channelized(path, row, cache, *key)
            spec, n = render(x, records[0])
            for rec in records:
                count += cut(spec, n, rec, dest)
        print(row["file"], count, expected, flush=True)
    if count != expected:
        raise ValueError("Missing extracted clips")
    return count


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name", help="Name of a locked extension, such as external")
    ap.add_argument("originals", type=Path, help="Directory of exact finder inputs")
    ap.add_argument("--cache", type=Path, required=True, help="Directory for wide receiver data")
    ap.add_argument("--out", type=Path, default=benchmark.HERE)
    ap.add_argument("--registry", type=Path, nargs="+", default=[ROOT / "external-captures.json"])
    args = ap.parse_args()
    registry = {r["sha256"]: r for path in args.registry for r in load_json(path)}
    print("Verified", restore(args.name, args.originals, args.cache, args.out, registry))


if __name__ == "__main__":
    main()
