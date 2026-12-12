"""Pre-release check for alternate FSK lobes, repeated audio, timing and provenance."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path

import numpy as np
from scipy import fft

from ... import benchmark, measure
from .coverage import compressed, read_line, write_line
from .publish import write
from .resolve import load_json
from .survey import digest


def alternate(samples, pitch, edges):
    """Look for a competing narrowband signal that keys during target gaps.

    Test sub-band powers integrated over mark cores and internal silences. Use
    robust levels and require a complementary carrier across multiple changes.
    """
    pairs = [(int(8000 * a), int(8000 * b)) for k in edges for a, b, m in k]
    n = 248
    hop = 64
    if len(samples) < n or len(pairs) < 5:
        return None
    x = np.lib.stride_tricks.sliding_window_view(samples, n)[::hop]
    centers = np.arange(len(x)) * hop + n // 2
    key = np.zeros(len(x), bool)
    gap = key.copy()
    for i, (a, b) in enumerate(pairs):
        margin = min(int(0.24 * (b - a)), 90)
        key |= (a + margin <= centers) & (centers < b - margin)
        if i:
            left = pairs[i - 1][1]
            margin = min(int(0.24 * (a - left)), 90)
            gap |= (left + margin <= centers) & (centers < a - margin)
    if key.sum() < 16 or gap.sum() < 12:
        return None
    width = 512
    watts = abs(fft.rfft(x.astype("f") * np.hanning(n).astype("f"), n=width, axis=-1)[:, 26:65]) ** 2
    f = np.arange(26, 65) * (8000 / width)
    main = int(np.argmin(abs(f - pitch)))
    on = np.median(watts[key], axis=0)
    off = np.median(watts[gap], axis=0)
    plausible = (
        (abs(f - pitch) > 60) & (abs(f - pitch) < 244) & (off > on * 3.8) & (off > on[main] * 0.13)
    )
    if not plausible.any():
        return None
    peak = int(np.argmax(off * plausible))
    a = watts[key | gap, main]
    b = watts[key | gap, peak]
    if min(a.std(), b.std()) <= 0:
        return None
    corr = float(np.corrcoef(a, b)[0, 1])
    high = 10 * np.log10((off[peak] + 1e-10) / (on[peak] + 1e-10))
    ratio = 10 * np.log10((off[peak] + 1e-10) / (on[main] + 1e-10))
    return dict(
        correlation=round(corr, 4),
        contrast_db=round(float(high), 2),
        relative_db=round(float(ratio), 2),
        delta=round(float(f[peak] - pitch), 2),
        flag=bool(corr <= -0.37 and high >= 6.5),
    )


def job(item):
    root, record, c, g = item
    pcm = benchmark.clip_audio(root, record, c)
    guide = g["guide"]
    if (
        g["id"] != c["id"]
        or g["pcm_sha256"] != c["pcm_sha256"]
        or guide["relative"] is not True
        or g["waveform"] != record["channel"]["review_id"]
    ):
        raise ValueError("Different ledger identity")
    sequence = ["".join(m for _, _, m in k) for k in guide["edges"]]
    if sequence != measure.patterns(c["text"])[0]:
        raise ValueError("Different keyed text")
    raw = np.frombuffer(pcm, dtype="<i2")
    score = alternate(raw, guide["pitch"], guide["edges"])
    if score:
        score.update(id=c["id"], split=record["channel"]["split"])
    return score


def generate(folder, report, prior):
    keys = set()
    pcm = set(prior)
    guides = read_line(folder / "evidence.jsonl.gz")
    for r in read_line(folder / "catalog.jsonl.gz"):
        ch = r["channel"]
        name = ch["capture_sha256"]
        for clip in r["clips"]:
            k = clip["id"]
            if k in keys or clip["pcm_sha256"] in pcm:
                raise ValueError("Duplicate key or waveform " + k)
            keys.add(k)
            pcm.add(clip["pcm_sha256"])
            g = next(guides)
            row = report[ch["split"]][name]
            row.update(
                clips=1, symbols=len(g["guide"]["edges"]), frames=clip["end_frame"] - clip["start_frame"]
            )
            row[ch["search"]] += 1
            row.update(clip["conditions"])
            yield folder, r, clip, g
    if next(guides, None) is not None:
        raise ValueError("Unmatched ledger keys")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--prior", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    lock = load_json(args.folder / "lock.json")
    for k in ("catalog", "evidence"):
        if lock[k] != digest(args.folder / (k + ".jsonl.gz")):
            raise ValueError("Changed extraction")
    prior = {c["pcm_sha256"] for r in benchmark.corpus(args.prior)["recordings"] for c in r["clips"]}
    report = defaultdict(lambda: defaultdict(Counter))
    jobs = generate(args.folder, report, prior)
    count = 0
    flagged = []
    path = args.folder / "screen.jsonl.gz"
    with ThreadPoolExecutor(args.workers) as pool, compressed(path) as dst:
        while items := list(islice(jobs, 384)):
            for result in pool.map(job, items):
                count += 1
                if result:
                    write_line(dst, result)
                    if result["flag"]:
                        flagged.append(result)
            if count % 7680 == 0:
                print(count, len(flagged), flush=True)
    if count != sum(x["clips"] for x in lock["split"].values()):
        raise ValueError("Row count mismatch")
    summary = dict(
        catalog=lock["catalog"],
        evidence=lock["evidence"],
        checked=count,
        flags=flagged,
        report=report,
        ledger=digest(path),
    )
    write(args.folder / "screen.json", summary)
    print(count, len(flagged), flush=True)


if __name__ == "__main__":
    main()
