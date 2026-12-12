"""Measure the scored WAVs using the reviewed Morse boundaries where available."""

import argparse
from collections import defaultdict
from difflib import SequenceMatcher
import gzip
import hashlib
import json
import re
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d, percentile_filter

try:
    from . import benchmark
except ImportError:  # Direct invocation in the checkout
    import benchmark

CODES = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
        ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. "
        "----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.".split(),
    )
)
CODES.update(
    {
        ".": ".-.-.-",
        ",": "--..--",
        "?": "..--..",
        "/": "-..-.",
        "-": "-....-",
        "&": ".-...",
        "(": "-.--.",
        "=": "-...-",
        "+": ".-.-.",
        "<BT>": "-...-",
        "<AR>": ".-.-.",
        "<AS>": ".-...",
        "<SK>": "...-.-",
        "<KN>": "-.--.",
        "<CT>": "-.-.-",
        "<SN>": "...-.",
        "<HH>": "........",
        "<SOS>": "...---...",
        "'": ".----.",
        ")": "-.--.-",
        ":": "---...",
        ";": "-.-.-.",
        '"': ".-..-.",
        "@": ".--.-.",
        "_": "..--.-",
        "!": "-.-.--",
        "$": "...-..-",
    }
)
METHOD = "cw-clip-v1"


def patterns(text):
    marks, word_starts = [], set()
    for word in text.split():
        word_starts.add(len(marks))
        marks.extend(CODES[t] for t in re.findall(r"<[^>]+>|.", word))
    return marks, word_starts


def load_guides(directory, requested=None):
    """Return pitch hints and character bounds (seconds, relative to the scored WAV)."""
    guides = defaultdict(dict)
    nov = directory / "nov29/aligned-first-copies.jsonl.gz"
    with gzip.open(nov, "rt") as stream:
        for row in map(json.loads, stream):
            guides[row["clip"]].setdefault("groups", []).append(
                [(o[0], o[1], o[3]) for o in row["observations"]]
            )
    with gzip.open(directory / "clip-evidence.jsonl.gz", "rt") as stream:
        for row in map(json.loads, stream):
            guide = guides[row["id"]]
            guide["pitch"] = row["reader_a_carrier"]
            guide["relative"] = True
            guide["groups"] = [[(o[0], o[1], o[2]) for o in row["reader_b"]["first_pass_segments"]]]
    with (directory / "source-candidates.jsonl").open() as stream:
        candidates = defaultdict(list)
        for row in map(json.loads, stream):
            if "clip" in row:
                candidates[row["candidate"]].append(row)
    with gzip.open(directory / "candidate-evidence.jsonl.gz", "rt") as stream:
        for row in map(json.loads, stream):
            for candidate in candidates[row["candidate"]]:
                guide = guides[candidate["clip"]]
                if "source_groups" in row:
                    if not candidate["clip"].startswith("gqrx-"):
                        guide["pitch"] = row["carrier_hz"]
                    a, b = candidate["scored_frames"]
                    guide["groups"] = [
                        [g for g in row["source_groups"] if a <= 8000 * (g[0] + g[1]) / 2 < b]
                    ]
                elif "clock_segments" in row["evidence"]:
                    guide["pitch"] = 754
                    guide["relative"] = True
                    delta = (candidate["review_frames"][0] - candidate["scored_frames"][0]) / 8000
                    guide["groups"] = [
                        [
                            (a + delta, b + delta, code)
                            for a, b, code, _ in row["evidence"]["clock_segments"]
                            if 0
                            <= (a + b) / 2 + delta
                            < (candidate["scored_frames"][1] - candidate["scored_frames"][0]) / 8000
                        ]
                    ]
    folder = directory / "hdsdr-dec05"
    with gzip.open(folder / "decisions.jsonl.gz", "rt") as stream:
        selected = defaultdict(list)
        for row in map(json.loads, stream):
            selected[row["id"]].append(row)
    with tarfile.open(folder / "review-evidence.tar.gz", "r|gz") as archive:
        hand_index = defaultdict(int)
        for member in archive:
            if member.name not in {"blind-reads.jsonl", "blind-inspected.jsonl"}:
                continue
            hand = member.name == "blind-inspected.jsonl"
            for row in map(json.loads, archive.extractfile(member)):
                key = row["id"]
                ranges = row.get("ranges", [row]) if hand else [row]
                for decision in selected.get(key, []):
                    if ("blind_range" in decision) != hand or (
                        hand
                        and not hand_index[key] <= decision["blind_range"] < hand_index[key] + len(ranges)
                    ):
                        continue
                    group = ranges[decision["blind_range"] - hand_index[key]] if hand else row
                    letters = group["letters"][decision["blind_first"] : decision["blind_last"] + 1]
                    guides[decision["clip_id"]] = dict(
                        pitch=decision["measured_pitch_hz"],
                        edges=[
                            [(m["start"], m["end"], m["mark"]) for m in letter["marks"]]
                            for letter in letters
                        ],
                    )
                if hand:
                    hand_index[key] += len(ranges)
    with gzip.open(directory / "targeted-rescan" / "decisions.jsonl.gz", "rt", encoding="utf8") as stream:
        for trial in map(json.loads, stream):
            for cut in trial["clips"]:
                guides[cut["id"]] = dict(pitch=cut["pitch_hz"], edges=cut["edges"], relative=True)
    december = directory / "dec06-20m" / "decisions.jsonl.gz"
    if december.exists():
        with gzip.open(december, "rt", encoding="utf8") as stream:
            for cut in map(json.loads, stream):
                if cut["status"] == "scored":
                    guides[cut["clip_id"]] = dict(pitch=cut["pitch_hz"], edges=cut["edges"], relative=True)
    if requested:
        expected = {k: v for k, v in requested.items() if k.startswith("r12-")}
        for path in sorted((directory / "dec12/accepted").glob("*-evidence.jsonl.gz")):
            if not expected:
                break
            lock = path.with_name(path.name.removesuffix("-evidence.jsonl.gz") + "-lock.json")
            if hashlib.sha256(path.read_bytes()).hexdigest() != json.loads(lock.read_bytes())["evidence"]:
                raise ValueError("Changed review evidence " + path.name)
            with gzip.open(path, "rb") as stream:
                for row in map(json.loads, stream):
                    key = row["id"]
                    if key not in expected:
                        continue
                    if expected.pop(key) != row["pcm_sha256"]:
                        raise ValueError("Timing evidence belongs to another waveform " + key)
                    guides[key] = row["guide"]
        if expected:
            raise ValueError(f"Missing reviewed marks for {len(expected)} clips")
    return guides


def pulses(env, threshold):
    edges = np.diff(np.r_[False, env > threshold, False].astype(int))
    runs = np.column_stack((np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))
    return runs[(runs[:, 1] - runs[:, 0]) >= 9]  # one sample per millisecond


def match(env, codes):
    """Seek an ordered one-to-one match of observed pulses to the expected marks."""
    units = np.array([1 if ch == "." else 3 for ch in "".join(codes)])
    if not len(units) or len(env) < 10:
        return None
    lo, hi = np.percentile(env, [10, 90])

    thresholds = [lo + (hi - lo) * f for f in (0.5, 0.4, 0.32, 0.6, 0.23, 0.7, 0.16)]
    if len(env) > 800:
        crest = percentile_filter(env, 85, size=401, mode="nearest")
        thresholds.extend(crest * f for f in (0.48, 0.36))
    for threshold in thresholds:
        runs = pulses(env, threshold)
        if len(runs) != len(units):
            continue
        durations = np.diff(runs, axis=1).ravel() / units
        unit = np.median(durations)
        errors = np.abs(np.log(durations / unit))
        loss = np.mean(errors)
        if 10 <= unit <= 250 and loss < 0.29 and max(errors) < 0.94:
            return runs
    return None


def get_edges(env, codes, guide, offset):
    if "edges" in guide:
        edges = guide["edges"]
        if ["".join(m[2] for m in group) for group in edges] == codes:
            origin = 0 if guide.get("relative") else offset
            return [
                np.array([[round((m[0] - origin) * 1000), round((m[1] - origin) * 1000)] for m in group])
                for group in edges
            ], "reviewed-marks"
    # Prefer complete copies. Partial alignment needs a matching sequence of
    # at least three characters and may leave unmatched portions unmeasured.
    candidates = []
    for obs in guide.get("groups", []):
        observed = [o[2] for o in obs]
        if observed == codes:
            candidates.insert(0, list(obs))
        else:
            aligned = [None] * len(codes)
            for i, j, n in SequenceMatcher(None, codes, observed, autojunk=False).get_matching_blocks():
                if n >= 3:
                    aligned[i : i + n] = obs[j : j + n]
            if any(aligned):
                candidates.append(aligned)
    for obs in candidates:
        origin = 0 if guide.get("relative") else offset
        bounds = [
            (round((o[0] - origin) * 1000), round((o[1] - origin) * 1000)) if o else None for o in obs
        ]
        bounds = [b if b and b[0] >= -8 and b[1] <= len(env) + 8 else None for b in bounds]
        groups = []
        for i, (bound, code) in enumerate(zip(bounds, codes)):
            if bound is None:
                groups.append(None)
                continue
            a, b = bound
            # Keep half of each neighbouring gap, capped to avoid unrelated impulses.
            lo = max(0, a - 35, (bounds[i - 1][1] + a) // 2 if i and bounds[i - 1] else 0)
            hi = min(
                len(env),
                b + 35,
                (b + bounds[i + 1][0]) // 2 if i + 1 < len(bounds) and bounds[i + 1] else len(env),
            )
            runs = match(env[lo:hi], [code])
            if (
                runs is not None
                and abs(int(runs[0, 0]) + lo - a) < 32
                and abs(int(runs[-1, 1]) + lo - b) < 32
            ):
                groups.append(runs + lo)
            else:
                groups.append(None)
        if sum(len(g) for g in groups if g is not None) >= max(3, sum(map(len, codes)) * 0.35):
            return groups, "reviewed-character-windows"
    runs = match(env, codes)
    if runs is None:
        return [None] * len(codes), "unresolved"
    return np.split(runs, np.cumsum(list(map(len, codes)))[:-1]), "whole-clip-alignment"


def measure(samples, rate, text, guide, nominal=None, offset=0):
    codes, words = patterns(text)
    x = np.asarray(samples, dtype=float)
    freq, spec = signal.welch(x, rate, nperseg=min(2048, len(x)), nfft=4096)
    hint = guide.get("pitch") or nominal
    band = (abs(freq - hint) <= 48) if hint else ((freq >= 350) & (freq <= 1200))
    pitch = float(freq[np.flatnonzero(band)[np.argmax(spec[band])]])
    base = x * np.exp(-2j * np.pi * pitch * np.arange(len(x)) / rate)
    # A 1 ms grid and 3 ms Gaussian smoother resolve fast dots.
    down = signal.resample_poly(base, 1000, rate)
    env = np.abs(gaussian_filter1d(down.real, 3) + 1j * gaussian_filter1d(down.imag, 3))
    groups, alignment = get_edges(env, codes, guide, offset)
    classes = defaultdict(list)
    if alignment == "unresolved":
        for sigma in (5, 8, 1.7):
            env = abs(gaussian_filter1d(down.real, sigma) + 1j * gaussian_filter1d(down.imag, sigma))
            groups, alignment = get_edges(env, codes, guide, offset)
            if alignment != "unresolved":
                break
    on, off, pairs = [], [], []
    for i, (runs, code) in enumerate(zip(groups, codes)):
        if runs is None:
            continue
        for j, ((a, b), symbol) in enumerate(zip(runs, code)):
            classes[symbol].append(b - a)
            on.append((a, b))
            if j:
                prev = runs[j - 1]
                gap = a - prev[1]
                classes["element"].append(gap)
                off.append((prev[1], a))
                pairs.append((a - prev[0]) / (2 if code[j - 1] == "." else 4))
        if i and groups[i - 1] is not None:
            a, b = groups[i - 1][-1, 1], runs[0, 0]
            if b > a:
                classes["word" if i in words else "letter"].append(b - a)
                off.append((a, b))
    n = len(on)
    result = dict(
        method=METHOD,
        alignment=alignment,
        expected_marks=sum(map(len, codes)),
        measured_marks=n,
        dit_marks=len(classes["."]),
        dah_marks=len(classes["-"]),
        element_gaps=len(classes["element"]),
        letter_gaps=len(classes["letter"]),
        word_gaps=len(classes["word"]),
    )
    if not n:
        return result
    result["tone_hz"] = round(pitch, 1)

    def put(key, value, digits=2):
        result[key] = round(float(value), digits)

    for name, durations in (
        ("dit_mark_ms", classes["."]),
        ("dah_mark_ms", classes["-"]),
        ("element_gap_ms", classes["element"]),
    ):
        if durations:
            put(name, np.median(durations), 1)
    if len(classes["."]) >= 2 and len(classes["-"]) >= 2:
        put("dah_dit_ratio", np.median(classes["-"]) / np.median(classes["."]), 3)

    # Use key-down + key-up cycles to cancel a consistent mark-edge bias.
    unit_samples = pairs if len(pairs) >= 3 else classes["."] + [m / 3 for m in classes["-"]]
    unit = np.median(unit_samples)
    if n >= 3 and unit > 0:
        put("dit_ms", unit, 1)
        put("character_wpm", 1200 / unit, 1)
        residuals = []
        for k in (".", "-", "element"):
            vals = classes[k]
            if len(vals) >= 3:
                residuals.extend(abs(np.asarray(vals) / np.median(vals) - 1))
        if len(residuals) >= 8:
            put("element_jitter_pct", 100 * np.median(residuals), 1)
        for key in ("letter", "word"):
            vals = classes[key]
            if vals:
                put(key + "_gap_ms", np.median(vals), 1)
            if len(vals) >= 2:
                put(key + "_spacing_ratio", np.median(vals) / ((3 if key == "letter" else 7) * unit), 3)
            if len(vals) >= 3:
                put(key + "_jitter_pct", 100 * np.median(abs(np.asarray(vals) / np.median(vals) - 1)), 1)
        if result["letter_gaps"] >= 3 and result["word_gaps"] >= 2:
            stretch = (4 * np.median(classes["letter"]) + np.median(classes["word"])) / (19 * unit)
            put("farnsworth_ratio", stretch, 3)
            put("effective_wpm", 60000 / (unit * (31 + 19 * stretch)), 1)
    # Rectangular +/-125 Hz on the mixed signal, with zero-padding to limit wraparound.
    pad = 256
    padded = np.pad(down, (pad, pad))
    spectrum = np.fft.fft(padded)
    spectrum[abs(np.fft.fftfreq(len(padded), 0.001)) > 125] = 0
    power = abs(np.fft.ifft(spectrum)[pad:-pad]) ** 2

    def interiors(intervals):
        result = []
        for a, b in intervals:
            a, b = max(0, a), min(b, len(power))
            inset = max(5, (b - a) // 4)
            if b - a - 2 * inset >= 6:
                result.append(float(np.mean(power[a + inset : b - inset])))
        return np.array(result)

    high, low = interiors(on), interiors(off)
    if len(high) >= 3 and len(low) >= 3:
        h, l = np.median(high), np.median(low)
        if h > l > 0:
            put("snr_250hz_db", 10 * np.log10((h - l) / l), 1)
        if len(high) >= 8 and min(high) > 0:
            lo, hi = np.percentile(high, [10, 90])
            put("mark_level_span_db", 10 * np.log10(hi / lo), 1)
    return result


def synthetic_guide(recording, clip):
    # A stronger interferer can hide the target completely. Follow the known
    # target edges saved before adding noise or QRM, including any time warp.
    codes, _ = patterns(clip["text"])
    runs = clip["qa"]["mark_edges_ms"]
    if len(runs) != sum(map(len, codes)):
        raise ValueError(f"Synthetic mark count differs from reference for {clip['id']}")
    start = 0
    edges = []
    for code in codes:
        group = runs[start:start + len(code)]
        edges.append([(a / 1000, b / 1000, mark) for (a, b), mark in zip(group, code)])
        start += len(code)
    return dict(edges=edges, relative=True, pitch=recording["derivation"]["parameters"]["parent_pitch_hz"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=benchmark.CATALOG)
    parser.add_argument("--check", action="store_true", help="Verify without rewriting")
    parser.add_argument("--output", type=Path, help="Separate measured single-file catalog")
    args = parser.parse_args()
    if args.output and args.check:
        parser.error("Choose either --check or --output")
    if ("parts" in json.loads(args.catalog.read_bytes()) and not args.check
            and (not args.output or args.output.resolve() == args.catalog.resolve())):
        parser.error("Use --check or --output FILE to preserve the multipart catalog and checksums")
    data = benchmark.corpus(args.catalog)
    requested = {c["id"]: c["pcm_sha256"] for r in data["recordings"] for c in r["clips"]
                 if c["id"].startswith("r12-")}
    guides = (load_guides(benchmark.HERE / "review", requested)
              if any(not r.get("synthetic") for r in data["recordings"]) else {})
    for recording in data["recordings"]:
        # Pitches documented in public-audio.md for the three prepared CC0 sources.
        pitch = recording.get("channel", {}).get("tone_hz")
        if recording["id"].startswith("dod-23735"):
            pitch = 783
        elif recording["id"].startswith("freesound-"):
            pitch = 702 if "paddle" in recording["id"] else 631
        for clip in recording["clips"]:
            raw = benchmark.clip_audio(args.catalog.parent, recording, clip)
            guide = guides.get(clip["id"], {})
            if recording.get("synthetic"):
                guide = synthetic_guide(recording, clip)
            previous = clip.get("measurements", {})
            alignment = previous.get("alignment")
            clip["measurements"] = measure(
                np.frombuffer(raw, "<i2"),
                recording["sample_rate"],
                clip["text"],
                guide,
                pitch,
                clip["start_frame"] / recording["sample_rate"],
            )
            if recording.get("synthetic") and alignment:
                clip["measurements"]["alignment"] = alignment
            if args.check and clip["measurements"] != previous:
                raise ValueError("Changed clip measurements for " + clip["id"])
    benchmark.validate(data)
    if args.check:
        print("Verified", sum(len(r["clips"]) for r in data["recordings"]), "measurements")
        return
    output = args.output or args.catalog
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "catalog"
        staged.write_text(json.dumps(data, indent=2) + "\n", encoding="utf8")
        staged.replace(output)


if __name__ == "__main__":
    main()
