"""Extract only witnessed keying. Freeze exact PCM, original clocks, sending measurements and evidence."""

import argparse
import hashlib
import json
import statistics
import wave
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from ... import benchmark, measure
from .consensus import text
from .coverage import compressed, read_line, write_line
from .interference import assess
from .resolve import folder, load_json, registry
from .survey import AUDIO, RATE, digest, save_wave


def guide(row):
    a, b = row["bounds"]
    edges = []
    for key in row["keys"]:
        group = []
        for (x, y), mark in zip(key["marks"], key["pattern"], strict=True):
            if not a <= round(x * AUDIO) < round(y * AUDIO) <= b:
                raise ValueError("Marks are outside the extract")
            group.append([round(x - a / AUDIO, 7), round(y - a / AUDIO, 7), mark])
        edges.append(group)
    return dict(
        relative=True, pitch=round(statistics.median(k["hz"] for k in row["keys"]), 3), edges=edges
    )


def contextualize(src):
    if src["file"].startswith("noise_"):
        return "CWformer training receiver noise"
    if src.get("family"):
        return "CWformer archive, " + src["family"]
    if src.get("original_id"):
        return "Prepared public source, " + src["original_id"]
    if src["file"].startswith("HDSDR"):
        return "HDSDR, native I/Q"
    if src["file"].startswith("websdr"):
        return "WebSDR receiver audio"
    return "Gqrx, " + ("receiver audio" if src["mode"] == "audio" else "native I/Q")


def descriptor(src, c, path):
    frames = (c["stop"] - c["first"]) // 6
    tun = c["tuning"]
    origin = c["first"] / RATE
    time = src.get("start_utc")
    utc = None
    if time:
        utc = (
            datetime.fromisoformat(time.replace("Z", "+00:00")) + timedelta(seconds=origin)
        ).isoformat()
    rf = None
    if src.get("center_hz") and src.get("mode") != "audio":
        rf = (src["center_hz"] + tun) / 1000
    key = ":".join(str(c[k]) for k in ("source", "first", "stop", "stream", "id", "center", "k"))
    if c.get("supplement"):
        key += ":supplement"
    if c.get("faint"):
        key += ":faint"
    if c.get("timing"):
        key += ":timing"
    if c.get("quiet"):
        key += ":quiet"
    if "reader_study" in c:
        # Several independent pairs can recover disjoint spans of the same WAV.
        study = c["reader_study"]
        if not isinstance(study, str) or not study.isascii() or not study.isalnum():
            raise ValueError("Invalid reader study")
        key += ":reader:" + study
    name = "d12-" + hashlib.sha256(key.encode()).hexdigest()[:20]
    channel = dict(
        capture_file=src["file"],
        capture_sha256=src["sha256"],
        capture_sample_rate=src["rate"],
        capture_frames=src["frames"],
        capture_mode=src.get("mode", "iq"),
        capture_recorded_utc=time,
        capture_center_hz=src.get("center_hz"),
        stream=c["stream"],
        offset_hz=tun,
        render_start_capture_seconds=origin,
        render_end_capture_seconds=origin + frames / AUDIO,
        bounds_48k=[c["first"], c["stop"]],
        core_48k=[c["lo"], c["hi"]],
        tone_hz=700,
        filter_hz=c["width"],
        method="find-cw-20261212",
        slice_center_hz=c["center"],
        fft_seconds=c["n"],
        receiver_bin=c["k"],
        pcm_gain=c["gain"],
        survey=c["pack"],
        search=c["search"],
        review_id=c["id"],
        split=c["split"],
    )
    if src.get("original_sha256"):
        channel["original_sha256"] = src["original_sha256"]
        channel["event"] = src["event"]
    if c.get("supplement"):
        channel["supplement"] = True
    if c.get("faint"):
        channel["faint"] = True
    if c.get("timing"):
        channel["timing"] = True
    if c.get("quiet"):
        channel["quiet"] = True
    if "reader_study" in c:
        channel["reader_study"] = c["reader_study"]
    if src.get("frequency_uncertainty_hz"):
        channel["frequency_uncertainty_hz"] = src["frequency_uncertainty_hz"]
    recording = dict(
        id=name,
        file=path.name,
        sha256=digest(path),
        sample_rate=AUDIO,
        frames=frames,
        clips=[],
        recorded_utc=utc,
        frequency_khz=rf,
        source=contextualize(src),
        usage="holdout" if c["split"] in ("original_holdout", "test", "guard") else "development",
        activity_context=dict(
            type="unclassified", source="Full recording search without event inference"
        ),
        channel=channel,
    )
    return recording


def checked_copy(wav, c):
    with wave.open(str(wav), "rb") as file:
        if (file.getnchannels(), file.getsampwidth(), file.getframerate()) != (1, 2, AUDIO):
            raise ValueError(wav)
        pcm = file.readframes(file.getnframes())
    if (
        len(pcm) != 2 * ((c["stop"] - c["first"]) // 6)
        or hashlib.sha256(b"8000/2/" + pcm).hexdigest() != c["id"]
    ):
        raise ValueError("Original review WAV changed after transcription")
    return pcm


def annotate(job):
    src, rows, wav, directory = job
    c = rows[0]["channel"]
    pcm = checked_copy(wav, c)
    if src["sha256"] != c["source"] or not any(
        c["split"] == split
        and x * RATE <= c["first"] * src["rate"]
        and c["stop"] * src["rate"] < y * RATE + src["rate"]
        for x, y, split in src["partition"]
    ):
        raise ValueError("Split does not match original")
    r = descriptor(src, c, wav)
    notes = []
    rows = sorted(rows, key=lambda row: row["bounds"])
    for row in rows:
        if row["channel"] != c or text(row["keys"]) != row["text"]:
            raise ValueError("Mismatched target or carrier")
        g = guide(row)
        a, b = row["bounds"]
        raw = pcm[2 * a : 2 * b]
        path = directory / (row["id"] + ".wav")
        sha = benchmark.digest(raw)
        m = measure.measure(np.frombuffer(raw, "<i2"), AUDIO, row["text"], g)
        if m["alignment"] != "reviewed-marks" or m["expected_marks"] != m["measured_marks"]:
            raise ValueError("Literal copy differs from reviewed mark evidence")
        tags = []
        for key, predicate, label in (
            ("snr_250hz_db", lambda x: x <= 5, "low-snr"),
            ("element_jitter_pct", lambda x: x > 10, "uneven-elements"),
            ("character_wpm", lambda x: x <= 10, "slow"),
            ("character_wpm", lambda x: x > 40, "fast"),
            ("mark_level_span_db", lambda x: x > 10, "varying-level"),
        ):
            if key in m and predicate(m[key]):
                tags.append(label)
        if abs(m["tone_hz"] - g["pitch"]) > 12:
            tags.append("competing-peak")
        neighbour = assess(np.frombuffer(raw, "<i2"), g["pitch"], c["width"])
        if neighbour["status"] == "peak":
            tags.append("nearby-carrier")
            if neighbour["db_relative"] >= 0:
                tags.append("stronger-neighbour")
        clip = dict(
            id=row["id"],
            start_frame=a,
            end_frame=b,
            text=row["text"],
            pcm_sha256=sha,
            measurements=m,
            activity=dict(
                type="unclassified",
                basis="acoustic",
                evidence="Keyed Morse with independent timed copies. Operating context unassigned.",
            ),
            sending_style="unclassified",
            conditions=tags or ["unclassified"],
        )
        if not path.exists():
            tmp = path.with_suffix(".partial")
            save_wave(tmp, raw)
            tmp.replace(path)
        if benchmark.clip_audio(directory.parent, r, clip) != raw:
            raise ValueError("Clip PCM differs from frozen read")
        r["clips"].append(clip)
        notes.append(
            dict(
                id=row["id"],
                pcm_sha256=sha,
                witness=row["witness"],
                key_range=[row["first"], row["last"]],
                bounds=[a, b],
                guide=g,
                indices_ab=[[k["a"], k["b"]] for k in row["keys"]],
                gaps=[k["gap"] for k in row["keys"]][:-1],
                waveform=c["id"],
                neighbour=neighbour,
                assessment=row["stats"],
            )
        )
        if "readers" in row:
            notes[-1].update(
                readers=row["readers"],
                proposal=row["proposal"],
                witnesses=row["witnesses"],
                confidence=row["confidence"],
                unfiltered_group=row["unfiltered_group"],
            )
            notes[-1]["indices_pair"] = notes[-1].pop("indices_ab")
            if any("positions" in k for k in row["keys"]):
                notes[-1]["reader_pairs"] = [k["pair"] for k in row["keys"]]
                notes[-1]["reader_indices"] = [k["positions"] for k in row["keys"]]
                notes[-1]["reader_certain"] = [k["certain"] for k in row["keys"]]
    benchmark.validate(dict(version=1, recordings=[r]))
    return r, notes


def split_padding(rows):
    """Adjacent isolates may both include the same key-up silence. Divide only that silence."""
    ordered = sorted(rows, key=lambda r: r["bounds"])
    for left, right in zip(ordered, ordered[1:]):
        if left["bounds"][1] <= right["bounds"][0]:
            continue
        a = left["keys"][-1]["marks"][-1][-1]
        b = right["keys"][0]["marks"][0][0]
        if a > b:
            raise ValueError("Two selected groups in the same WAV share a mark")
        edge = round((a + b) * 0.5 * AUDIO)
        right["bounds"][0] = left["bounds"][1] = edge
    return ordered


def jobs(args, manifest):
    groups = defaultdict(list)
    for row in read_line(args.choices / "choices.jsonl.gz"):
        c = row["channel"]
        key = tuple(c[s] for s in ("pack", "source", "first", "stream", "id", "center", "k"))
        groups[key].append(row)
    sources = {}
    for pack in manifest["observations"]:
        sources.update(registry(args.work, pack))
    for (name, source, _, _, ident, _, _), rows in sorted(groups.items()):
        path = folder(args.work, name) / "blind/audio" / (ident + ".wav")
        yield sources[source], split_padding(rows), path, args.out / "audio"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--choices", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    manifest = load_json(args.choices / "summary.json")
    if manifest["choices"] != digest(args.choices / "choices.jsonl.gz"):
        raise ValueError("Selections differ from summary")
    directory = args.out / "audio"
    directory.mkdir(exist_ok=True, parents=True)
    counts = defaultdict(Counter)
    tags = defaultdict(Counter)
    observed = []
    names = set()
    evidence = args.out / "evidence.jsonl.gz"
    catalog = args.out / "catalog.jsonl.gz"
    with (
        ProcessPoolExecutor(args.workers) as pool,
        compressed(catalog) as cat,
        compressed(evidence) as dst,
    ):
        for i, (rec, notes) in enumerate(pool.map(annotate, jobs(args, manifest), chunksize=4), 1):
            split = rec["channel"]["split"]
            for entry in [rec, *rec["clips"]]:
                if entry["id"] in names:
                    raise ValueError("Duplicate ID")
                names.add(entry["id"])
            counts[split]["channels"] += 1
            for c, n in zip(rec["clips"], notes, strict=True):
                counts[split].update(
                    dict(
                        clips=1,
                        frames=c["end_frame"] - c["start_frame"],
                        characters=len(c["text"]),
                        accepted_keys=len(n["guide"]["edges"]),
                    )
                )
                tags[split].update(c["conditions"])
                observed.append(c["pcm_sha256"])
                write_line(dst, n)
            write_line(cat, rec)
            if i % 200 == 0:
                print(i, len(observed), flush=True)
    if len(set(observed)) != len(observed):
        raise ValueError("Duplicate clip audio")
    for split, row in counts.items():
        for field in ("clips", "accepted_keys", "characters"):
            if row[field] != manifest["decisions"][split][field]:
                raise ValueError("Unexpected change during extraction")
    report = dict(
        choices=manifest["choices"],
        split=counts,
        tags=tags,
        evidence=digest(evidence),
        catalog=digest(catalog),
        pcm=digest_list(observed),
    )
    (args.out / "lock.json").write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
    print(json.dumps(report, indent=2))


def digest_list(observed):
    if not observed:
        raise ValueError("Empty extract")
    return hashlib.sha256("".join(sorted(observed)).encode()).hexdigest()


if __name__ == "__main__":
    main()
