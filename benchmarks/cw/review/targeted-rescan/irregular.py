"""Re-rank a completed RF survey for uneven sending without reading a transcript."""
import argparse
import collections
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy import fft, ndimage

from benchmarks.cw.find_candidates import (
    GRID, catalog_intervals, channelize, class_jitter, coincident_copy, open_capture, render,
)
from morse_decode.wideband import sha256, write_audio

ROOT = Path(__file__).resolve().parent


def jsonl(path):
    with gzip.open(path, "rt", encoding="utf8") as stream:
        return [json.loads(line) for line in stream]


def trials(capture, row):
    rate = capture.sample_rate
    first, end = (round(row[k] * rate) for k in ("start_s", "end_s"))
    duration = (end - first) / rate
    # Pad the spectrum to a fast length while keeping the original sample clock.
    n = fft.next_fast_len(end - first)
    spec = fft.fft(capture.read(first, end), n=n)
    hz = row["offset_hz"]
    full = channelize(spec, hz, n / rate)[:round(duration * GRID)]
    control = [channelize(spec, hz + delta, n / rate)[:len(full)] for delta in (-150, 150)]
    narrow = ndimage.gaussian_filter1d(full, 3.8)
    wide = ndimage.gaussian_filter1d(full, 1.9)
    envelopes = (abs(wide), abs(narrow))
    controls = np.median([abs(ndimage.gaussian_filter1d(x, 3))**2 for x in control], axis=0)
    dit = 1.2 / row["wpm"] * GRID
    phase_hz = np.angle(narrow[1:] * narrow[:-1].conj()) * GRID / (2 * np.pi)
    for left in range(0, max(1, len(full) - 900), 1350):
        right = min(len(full), left + 2800)
        if right - left < 850:
            continue
        masks, runs = [], []
        for env in envelopes:
            x = env[left:right]
            lo, hi = np.percentile(x, [15, 85])
            mask = x > lo + .44 * (hi - lo)
            edges = np.flatnonzero(np.diff(mask.astype("i1"), prepend=0, append=0)).reshape(-1, 2)
            masks.append(mask)
            runs.append(edges)
        iou = sum(masks[0] & masks[1]) / max(1, sum(masks[0] | masks[1]))
        if iou < .78:
            continue
        edges = runs[1]
        gaps = edges[1:, 0] - edges[:-1, 1]
        breaks = np.flatnonzero(gaps > 1.85 * dit)
        if len(breaks) < 2:
            continue
        first_mark, last_mark = breaks[0] + 1, breaks[-1]
        a = edges[first_mark, 0] - min(16, gaps[first_mark - 1] // 2)
        b = edges[last_mark, 1] + min(16, gaps[last_mark] // 2)
        measures = []
        for all_marks in runs:
            m = all_marks[(all_marks[:, 0] >= a) & (all_marks[:, 1] <= b)]
            if len(m) < 6:
                break
            measures.append(class_jitter(m[:, 1] - m[:, 0], m[1:, 0] - m[:-1, 1], dit))
        if len(measures) != 2 or any(m["element_jitter_proxy_pct"] is None for m in measures):
            continue
        jitters = [m["element_jitter_proxy_pct"] for m in measures]
        if min(jitters) < 10.8 or max(jitters) - min(jitters) > 6:
            continue
        measure = measures[1]
        if min(measure[k] for k in ("dot_count", "dash_count", "intra_gap_count")) < 2:
            continue
        on = masks[1][a:b]
        if on.mean() < .13 or on.mean() > .78:
            continue
        q = envelopes[1][left+a:left+b]**2
        carrier = np.median(q[on])
        noise = max(np.median(q[~on]), 1e-16)
        control = np.median(controls[left+a:left+b])
        on_off = 10 * np.log10(max(carrier / noise, 1e-16))
        contrast = 10 * np.log10(max(carrier / max(control, 1e-16), 1e-16))
        phase = phase_hz[left+a:left+b][on]
        phase_mad = np.median(abs(phase - np.median(phase)))
        if min(on_off, contrast) < 5 or phase_mad > 6:
            continue
        # Favor readable traces across both bandwidths; cap jitter's ranking credit
        # to avoid rewarding an envelope broken up by deep fades.
        score = min(min(jitters), 20) / 10 + iou + .055 * min(on_off, 24) + .045 * min(contrast, 24)
        score += .25 * row["quality"] - .13 * phase_mad
        yield dict(row, **measure, parent_start_s=row["start_s"], parent_end_s=row["end_s"],
                   start_s=round(row["start_s"] + (left+a)/GRID, 6),
                   end_s=round(row["start_s"] + (left+b)/GRID, 6),
                   wide_jitter_pct=jitters[0], bandwidth_iou=round(iou, 3),
                   narrow_contrast_db=round(float(on_off), 2), neighbor_contrast_db=round(float(contrast), 2),
                   phase_mad_hz=round(float(phase_mad), 2), irregular_score=round(float(score), 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--size", default=24, type=int)
    parser.add_argument("--catalog", type=Path, default=ROOT.parents[1]/"corpus.json")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf8"))["recordings"]
    sources = {r["file"]: r for r in json.loads((ROOT/"coverage.json").read_text(encoding="utf8"))}
    captures = {name: open_capture(args.captures/name) for name in sources}
    masks = {}
    for name, capture in captures.items():
        digest = sha256(capture.path)
        if digest != sources[name]["sha256"]:
            raise ValueError(f"Source hash mismatch for {name}")
        masks[name] = catalog_intervals(catalog, capture, digest)
    for r in jsonl(ROOT/"review-packs.jsonl.gz"):
        if r.get("batch") in (1, 2, 3):
            masks[r["file"]].append((r["start_s"], r["end_s"], r["offset_hz"]))
    rec = {r["id"]: r for r in catalog}
    for r in json.loads((ROOT/"web-gaps.json").read_text(encoding="utf8")):
        masks[rec[r["recording_id"]]["file"]].append((r["first"]/8000, r["end"]/8000, r["pitch"]))
    proposals = []
    examined = 0
    for r in jsonl(ROOT/"weak-candidates.jsonl.gz"):
        if r["marks"] < 7 or r["end_s"]-r["start_s"] < 1.7:
            continue
        if any(a < r["end_s"] and b > r["start_s"] and (hz is None or abs(hz-r["offset_hz"]) < 65)
               for a, b, hz in masks[r["file"]]):
            continue
        examined += 1
        proposals.extend(trials(captures[r["file"]], r))
    proposals.sort(key=lambda r:-r["irregular_score"])
    selected = []
    counts = collections.Counter()
    output = args.destination/"blind"
    output.mkdir(parents=True, exist_ok=False)
    # Reserve several positions for weaker signals when timing is still repeatable.
    for pool, limit in [(filter(lambda r:r["snr_proxy_db"] < 8, proposals), 5), (proposals, args.size)]:
        for r in pool:
            if len(selected) >= min(limit, args.size):
                break
            band = (r["file"], round(r["offset_hz"]/100))
            if counts[band] >= 3:
                continue
            if any(x["file"] == r["file"] and abs(x["offset_hz"]-r["offset_hz"]) < 70 and
                   abs(x["start_s"]-r["start_s"]) < 40 for x in selected):
                continue
            cap = captures[r["file"]]
            if coincident_copy(cap, r, masks[r["file"]]):
                continue
            key = (r["file"], r["start_s"], r["offset_hz"])
            anon = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:10]
            audio, gain = render(cap, r)
            wav = output/(anon + ".wav")
            write_audio(wav, audio)
            selected.append(dict(r, anon=anon, peak_gain=gain, batch=4, target_hz=700,
                                 wav_sha256=hashlib.sha256(wav.read_bytes()).hexdigest()))
            counts[band] += 1
    (args.destination/"review4-map.json").write_text(json.dumps(selected, indent=2)+"\n", encoding="utf8")
    print(f"{examined} eligible cells, {len(proposals)} proposals, {len(selected)} blind trials")


if __name__ == "__main__":
    main()
