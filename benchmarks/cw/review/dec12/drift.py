"""Apply the optional coherent drift bank to earlier sealed finder tiles.

Only new receiver centers are rendered. Every prior center remains available
under its existing hash. The registry and 48 kHz source clocks must match.
"""

import argparse
import gzip
import hashlib
import os
import shutil
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .coverage import read_line
from .resolve import HDSDR, load_json
from .restore import find_cw as finder
from .survey import ROOT, digest


def previous(sources, registry):
    """Read one or several four-pass surveys and check the complete set of tiles."""
    covered = defaultdict(list)
    locks = {}
    for name, path, coverage in sources:
        report = load_json(coverage)
        if digest(path) != report.get("survey_sha256", report.get("survey")):
            raise ValueError("Earlier survey no longer matches its coverage file")
        locks[name] = digest(path)
        seen = set()
        for r in read_line(path):
            key = (
                r["sha256"],
                r.get("stream", 0),
                r.get("center", 0),
                tuple(r["tile"]),
                tuple(r["bounds"]),
                r["split"],
            )
            if (
                key in seen
                or r["n"] != (r["bounds"][1] - r["bounds"][0] + finder.RATE - 1) // finder.RATE + 1
            ):
                raise ValueError("Duplicate tile or inconsistent grid")
            seen.add(key)
            covered[key].extend(c["k"] for c in r["channels"])
        if len(seen) != report["total"]["tiles"] or seen != set(covered):
            raise ValueError("Missing prior tiles")
    if {k[0] for k in covered} != set(registry):
        raise ValueError("Unexpected source list")
    return covered, locks


def tile(job):
    args, cache, known = job
    root, path, src, ch, center, lo, hi, left, right, begin, end, split, threshold, _ = args
    key = f"{src['sha256'][:20]}_{ch}_{center:+010}_{left:013}"
    ledger = root / "tiles" / (key + ".json.gz")
    if ledger.exists():
        return key
    raw = finder.channelized(path, src, cache, ch, center, begin, end)
    n = (len(raw) + finder.RATE - 1) // finder.RATE + 1
    picks = finder.dsp.new_sweeps(finder.dsp.slope_spectrum(raw), 16, known, n)
    channels = []
    if picks:
        spectrum, scale = finder.dsp.fft_block(raw)
        if scale != n:
            raise ValueError("Wrong review frequency grid")
        for k, score in picks:
            if not lo <= center + k / n < hi:
                continue
            pcm, gain = finder.dsp.render(spectrum, n, k, len(raw) // 6, width=184)
            ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
            target = root / "blind/audio" / (ident + ".wav")
            tmp = target.with_suffix(f".{os.getpid()}.partial")
            finder.dsp.save_wave(tmp, pcm)
            tmp.replace(target)
            channels.append(
                dict(id=ident, k=k, gain=gain, width=184, pitch=700, peak=score, search="drift")
            )
    row = dict(
        sha256=src["sha256"],
        file=src["file"],
        n=n,
        split=split,
        stream=ch,
        center=center,
        band=[lo, hi],
        bounds=[begin, end],
        tile=[left, right],
        threshold=threshold,
        peaks={"drift": picks},
        channels=channels,
    )
    tmp = ledger.with_suffix(".partial")
    tmp.write_bytes(gzip.compress(finder.json_bytes(row), compresslevel=3, mtime=0))
    tmp.replace(ledger)
    return key


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("survey", choices=("hdsdr", "legacy", "wide", "noise", "public", "external"))
    ap.add_argument("originals", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--cache", type=Path)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    out = args.out
    cache = args.cache or out
    for sub in ("tiles", "blind/audio"):
        (out / sub).mkdir(exist_ok=True, parents=True)
    if (out / "blind/ready").exists():
        raise ValueError("Already sealed")
    registry = ROOT / (args.survey + "-captures.json")
    if (out / "captures.json").exists() and digest(out / "captures.json") != digest(registry):
        raise ValueError("Changed manifest")
    rows = load_json(registry)
    shutil.copyfile(registry, out / "captures.json")
    if args.survey == "hdsdr":
        names = HDSDR
        folder = ROOT
    else:
        names = [args.survey]
        folder = cache
    sources = []
    for name in names:
        stem = name + "-" if folder == ROOT else ""
        sources.append((name, folder / (stem + "survey.jsonl.gz"), folder / (stem + "coverage.json")))
    covered, locks = previous(sources, {r["sha256"] for r in rows})
    stamp = dict(
        previous=locks,
        registry=digest(registry),
        threshold=16,
        width=184,
        implementation=digest(Path(finder.dsp.__file__)),
    )
    if (out / "drift.json").exists() and load_json(out / "drift.json") != stamp:
        raise ValueError("Incompatible prior run")
    finder.store_json(out / "drift.json", stamp)
    tasks = []
    for r in rows:
        finder.check_registry(r)
        path = args.originals / r["file"]
        if digest(path) != r["sha256"]:
            raise ValueError("Wrong original " + str(path))
        finder.prepare(path, r, cache)
        for job in finder.jobs(args.originals, out, r, 0.95):
            key = (r["sha256"], job[3], job[4], tuple(job[7:9]), tuple(job[9:11]), job[11])
            tasks.append((job, cache, covered.pop(key)))
    if covered:
        raise ValueError("Extra prior tile")
    print("checked", len(tasks), "tiles", flush=True)
    with ProcessPoolExecutor(args.workers) as pool:
        for i, key in enumerate(pool.map(tile, tasks), 1):
            if i % 50 == 0 or i == len(tasks):
                print(i, len(tasks), key, flush=True)
    finder.seal(out, rows, 0.95, True)


if __name__ == "__main__":
    main()
