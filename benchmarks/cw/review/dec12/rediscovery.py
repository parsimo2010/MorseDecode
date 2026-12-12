"""Audit finder recall by time and carrier on the earlier benchmark.

This post-lock comparison tests signal search against real confirmed keying.
It never reads historical transcripts, affects a split, or grades a symbol.
"""

import argparse
import hashlib
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from ... import benchmark
from .adjudicate import open_db
from .publish import write
from .resolve import PINNED, load_json
from .survey import RATE, ROOT, digest

STAGES = ("primary", "deep", "transient", "burst")


def estimate_pitch(bundle, rec, c):
    """Estimate an unresolved reference only from its checksum-verified waveform."""
    import numpy as np
    from scipy import signal

    rate = rec["sample_rate"]
    wave = np.frombuffer(benchmark.clip_audio(bundle, rec, c), dtype="<i2").astype(float)
    width = min(len(wave), round(0.15 * rate))
    f, _, z = signal.stft(wave, rate, nperseg=width, noverlap=width * 5 // 6, nfft=rate)
    power = abs(z) ** 2
    dynamic = np.quantile(power, 0.91, axis=1) - np.quantile(power, 0.2, axis=1)
    region = (f >= 200) & (f <= 1600)
    best = np.argmax(dynamic * region)
    peak = np.argmax(power.mean(axis=1) * region)
    if abs(best - peak) > 10 or dynamic[best] <= 0:
        return None
    return float(f[best])


def reference_intervals(path, bundle=None):
    raw = path.read_bytes()
    crlf = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if hashlib.sha256(crlf).hexdigest() != PINNED:
        raise ValueError("Historical benchmark differs")
    for rec in load_json(path)["recordings"]:
        # A seeded artificial static variant of the same published passage.
        if rec["file"] == "freesound-165450-offair-qrn.wav":
            continue
        ch = rec.get("channel", {})
        key = ch.get("capture_sha256", rec["sha256"])
        origin = ch.get("render_start_capture_seconds", 0)
        shift = ch.get("offset_hz")
        if ch and shift is None:
            shift = ch["rf_hz"] - ch["capture_center_hz"]
        for c in rec["clips"]:
            m = c["measurements"]
            hz = m.get("tone_hz")
            measured = hz is not None
            if not measured and bundle:
                hz = estimate_pitch(bundle, rec, c)
            frequency = hz
            if ch and hz is not None:
                frequency = shift + (hz - ch["tone_hz"])
            first = round(RATE * (origin + c["start_frame"] / rec["sample_rate"]))
            last = round(RATE * (origin + c["end_frame"] / rec["sample_rate"]))
            yield (
                key,
                dict(
                    id=c["id"],
                    first=first,
                    last=last,
                    hz=frequency,
                    nominal_hz=shift if ch else None,
                    conditions=tags(m) if measured else ["estimated" if hz else "unknown"],
                    measured=measured,
                ),
            )


def tags(m):
    result = ["total"]
    wpm = m.get("character_wpm")
    snr = m.get("snr_250hz_db")
    jitter = m.get("element_jitter_pct")
    if wpm and wpm <= 10:
        result.append("slow")
    if wpm and wpm > 40:
        result.append("fast")
    if snr is not None and snr <= 5:
        result.append("low-snr")
    if jitter is not None and jitter > 10:
        result.append("irregular")
    return result


def coverage(first, last, spans):
    if last <= first:
        raise ValueError("Empty truth")
    end = first
    n = 0
    for a, b in sorted(spans):
        i = max(a, end)
        j = min(b, last)
        n += max(0, j - i)
        end = max(end, b)
    if not 0 <= n <= last - first:
        raise ValueError("Overcount")
    return n / (last - first)


def assess(ref, spans):
    """Credit the union of actual channel bounds, including extraction overlap."""
    if ref["hz"] is None:
        return Counter(no_reference_pitch=1)
    tally = Counter(reference=1)
    first, last = ref["first"], ref["last"]
    for limit in (10, 18):
        selected = []
        for stage in STAGES:
            selected.extend(
                (a, b) for a, b, hz, s in spans if s == stage and abs(ref["hz"] - hz) <= limit
            )
            hit = coverage(first, last, selected)
            tally[stage + "_" + str(limit) + "hz_any"] += int(hit > 0)
            tally[stage + "_" + str(limit) + "hz_full"] += int(hit == 1)
    return tally


def run(work, name, path, out, bundle=None):
    folder = work / name
    archive = load_json(folder / "coverage.json")
    if digest(folder / "survey.jsonl.gz") != archive["survey_sha256"]:
        raise ValueError("Survey changed")
    original = load_json(folder / "captures.json")
    by_key = {row["sha256"]: row["file"] for row in original}
    truth = defaultdict(list)
    for key, ref in reference_intervals(path, bundle):
        if key in by_key:
            truth[key].append(ref)
    counts = defaultdict(Counter)
    by_source = defaultdict(Counter)
    exceptions = []
    diagnostics = []
    with closing(open_db(folder / "index.sqlite3")) as db:
        if db.execute("select count(*) from channels").fetchone()[0] != archive["total"]["channels"]:
            raise ValueError("Incomplete survey index")
        for key, rows in truth.items():
            intervals = defaultdict(list)
            for a, b, f, stage in db.execute(
                "select first,stop,center+1.0*k/n,search from channels where source=?", (key,)
            ):
                intervals[int(f // 20)].append((a, b, f, stage))
            for r in rows:
                bucket = int((r["hz"] or 0) // 20)
                spans = [
                    v
                    for i in range(bucket - 1, bucket + 2)
                    for v in intervals.get(i, ())
                    if v[0] < r["last"] and v[1] > r["first"]
                ]
                result = assess(r, spans)
                for keyname in r["conditions"]:
                    counts[keyname].update(result)
                by_source[by_key[key]].update(result)
                if (
                    not r["measured"]
                    or not result["burst_10hz_full"]
                    or (r["nominal_hz"] is not None and abs(r["hz"] - r["nominal_hz"]) >= 18)
                ):
                    near = (
                        min((abs(f - r["hz"]) for _, _, f, _ in spans), default=None)
                        if r["hz"] is not None
                        else None
                    )
                    entry = dict(
                        id=r["id"],
                        source=by_key[key],
                        distance_hz=near,
                        full18=bool(result["burst_18hz_full"]),
                        full10=bool(result["burst_10hz_full"]),
                        measured=r["measured"],
                        reference_hz=r["hz"],
                        nominal_hz=r["nominal_hz"],
                    )
                    diagnostics.append(entry)
                    if not result["burst_10hz_full"]:
                        exceptions.append(entry)
    report = dict(
        survey=archive["survey_sha256"],
        catalog_crlf=PINNED,
        groups=counts,
        sources=by_source,
        exceptions=exceptions,
        diagnostics=diagnostics,
    )
    write(out, report)
    print(name, counts["total"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("names", nargs="+", choices=("legacy", "wide", "public"))
    ap.add_argument("--catalog", type=Path, default=ROOT.parents[1] / "corpus.json")
    ap.add_argument("--bundle", type=Path)
    args = ap.parse_args()
    for name in args.names:
        run(args.folder, name, args.catalog, ROOT / (name + "-rediscovery.json"), args.bundle)
