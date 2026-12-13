"""Build, export and score the public CW recording corpus using Python's standard library."""

import argparse
import gzip
import hashlib
import json
import math
import re
import shutil
import sqlite3
import subprocess
import tempfile
import wave
from pathlib import Path


HERE = Path(__file__).resolve().parent
CATALOG = HERE / "corpus.json"
MEASURE_FIELDS = {
    "method": "TEXT", "alignment": "TEXT", "expected_marks": "INTEGER", "measured_marks": "INTEGER",
    "letter_gaps": "INTEGER", "word_gaps": "INTEGER", "tone_hz": "REAL", "snr_250hz_db": "REAL",
    "dit_ms": "REAL", "character_wpm": "REAL", "element_jitter_pct": "REAL",
    "letter_gap_ms": "REAL", "word_gap_ms": "REAL", "letter_jitter_pct": "REAL",
    "word_jitter_pct": "REAL", "letter_spacing_ratio": "REAL", "word_spacing_ratio": "REAL",
    "farnsworth_ratio": "REAL", "effective_wpm": "REAL", "mark_level_span_db": "REAL",
    "dit_marks": "INTEGER", "dah_marks": "INTEGER", "element_gaps": "INTEGER",
    "dit_mark_ms": "REAL", "dah_mark_ms": "REAL", "element_gap_ms": "REAL", "dah_dit_ratio": "REAL",
}


def validate_annotations(entry):
    for key, fields in (("activity_context", ("type", "source")), ("activity", ("type", "basis", "evidence"))):
        if key in entry and not all(isinstance(entry[key].get(f), str) and entry[key][f].strip() for f in fields):
            raise ValueError(f"Invalid {key} for {entry['id']}")
    m = entry.get("measurements")
    if m is None:
        return
    required = ("method", "alignment", "expected_marks", "measured_marks", "letter_gaps", "word_gaps")
    if not all(k in m for k in required) or m.keys() - MEASURE_FIELDS.keys():
        raise ValueError(f"Invalid measurement fields for {entry['id']}")
    for key, value in m.items():
        kind = MEASURE_FIELDS[key]
        valid = ((kind == "TEXT" and isinstance(value, str) and bool(value.strip()))
                 or (kind == "INTEGER" and type(value) is int and value >= 0)
                 or (kind == "REAL" and type(value) in (int, float) and math.isfinite(value)
                     and (key == "snr_250hz_db" or value >= 0)))
        if not valid:
            raise ValueError(f"Invalid {key} for {entry['id']}")
    if (m["measured_marks"] > m["expected_marks"] or
            ("farnsworth_ratio" in m and (m["letter_gaps"] < 3 or m["word_gaps"] < 2))):
        raise ValueError(f"Inconsistent measurement support for {entry['id']}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def withhold(records, exclusions):
    """Omit later disputed references while retaining the original sealed review trials."""
    pending = {entry["id"]: entry for entry in exclusions}
    if len(pending) != len(exclusions):
        raise ValueError("Duplicate exclusion")
    selected = []
    for r in records:
        kept = []
        for c in r["clips"]:
            x = pending.pop(c["id"], None)
            if x is None:
                kept.append(c)
            elif (x["text"], x["pcm_sha256"]) != (c["text"], c["pcm_sha256"]):
                raise ValueError("Reference changed since the blind spot check")
        if kept:
            selected.append(dict(r, clips=kept))
    if pending:
        raise ValueError("Unknown reference in exclusions")
    return selected


def corpus(path=CATALOG):
    data = json.loads(path.read_text(encoding="utf-8"))
    if "parts" in data:
        if data.get("version") != 1 or "recordings" in data:
            raise ValueError("Invalid multipart catalog")
        combined = []
        for part in data["parts"]:
            file = (path.parent / part["path"]).resolve()
            if not file.is_relative_to(path.parent.resolve()):
                raise ValueError("Catalog part outside benchmark directory")
            raw = file.read_bytes()
            if part["format"] == "json":
                # The older catalog is checked out with LF or CRLF.
                checked(raw.replace(b"\r\n", b"\n"), part["sha256"], file)
                records = json.loads(raw)["recordings"]
            elif part["format"] == "jsonl.gz":
                checked(raw, part["sha256"], file)
                with gzip.open(file, "rb") as stream:
                    records = list(map(json.loads, stream))
            else:
                raise ValueError("Unknown catalog part format")
            if len(records) != part["recordings"] or sum(len(r["clips"]) for r in records) != part["clips"]:
                raise ValueError(f"Changed catalog counts for {file}")
            combined.extend(records)
        if "withhold" in data:
            item = data["withhold"]
            f = (path.parent / item["path"]).resolve()
            if not f.is_relative_to(path.parent.resolve()):
                raise ValueError("Exclusions outside benchmark directory")
            raw = checked(f.read_bytes().replace(b"\r\n", b"\n"), item["sha256"], f)
            excluded = json.loads(raw)["clips"]
            if len(excluded) != item["clips"]:
                raise ValueError("Changed exclusion count")
            combined = withhold(combined, excluded)
        data = dict(version=1, recordings=combined)
    validate(data)
    return data


def validate(data):
    if data["version"] != 1:
        raise ValueError("Unsupported corpus format")
    seen = set()
    for recording in data["recordings"]:
        filename = recording["file"]
        if Path(filename).name != filename or recording["sample_rate"] <= 0:
            raise ValueError(f"Invalid recording: {filename}")
        if not recording["clips"] or not recording["source"] or recording["usage"] not in {"development", "holdout"}:
            raise ValueError(f"Missing clips, source or dataset split: {filename}")
        if "derivation" in recording or recording.get("synthetic"):
            origin = recording.get("derivation")
            if (recording.get("synthetic") is not True
                    or not isinstance(origin, dict)
                    or not all(isinstance(origin.get(k), str) and origin[k]
                               for k in ("parent_recording_id", "parent_clip_id", "parent_pcm_sha256", "transform"))
                    or not re.fullmatch(r"[a-f0-9]{64}", origin["parent_pcm_sha256"])
                    or not isinstance(origin.get("parameters"), dict)):
                raise ValueError(f"Invalid synthetic provenance: {filename}")
        channel = recording.get("channel")
        if channel is not None:
            capture_file = channel["capture_file"]
            if (Path(capture_file).name != capture_file
                    or not re.fullmatch(r"[a-f0-9]{64}", channel["capture_sha256"])
                    or not 0 < channel["tone_hz"] < recording["sample_rate"] / 2
                    or channel["filter_hz"] <= 0):
                raise ValueError(f"Invalid channel provenance: {filename}")
        end = 0
        for entry in [recording, *recording["clips"]]:
            validate_annotations(entry)
            key = entry["id"]
            if not re.fullmatch(r"[a-z0-9-]+", key) or key in seen:
                raise ValueError(f"Invalid or duplicate ID: {key}")
            seen.add(key)
            style = entry.get("sending_style", "unclassified")
            tags = entry.get("conditions", ["unclassified"])
            if (not isinstance(style, str) or not style.strip() or not isinstance(tags, list)
                    or not tags or any(not isinstance(tag, str) or not tag.strip() for tag in tags)):
                raise ValueError(f"Invalid sending style or reception conditions: {key}")
        for clip in recording["clips"]:
            if not all(type(clip[key]) is int for key in ("start_frame", "end_frame")):
                raise ValueError(f"Clip bounds must be integer sample frames: {clip['id']}")
            if not (end <= clip["start_frame"] < clip["end_frame"] <= recording["frames"]):
                raise ValueError(f"Overlapping or invalid clip: {clip['id']}")
            if not clip["text"].strip() or not re.fullmatch(r"[a-f0-9]{64}", clip["pcm_sha256"]):
                raise ValueError(f"Missing transcript or PCM hash: {clip['id']}")
            end = clip["end_frame"]


def pcm(path, rate, frames, first=0, end=None):
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()) != (rate, 1, 2, frames):
            raise ValueError(f"Unexpected WAV format or length: {path}")
        wav.setpos(first)
        return wav.readframes((frames if end is None else end) - first)


def audio_path(clip):
    return Path("audio") / (clip["id"] + ".wav")


def checked(data, expected, path):
    if digest(data) != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")
    return data


def clip_audio(directory, recording, clip):
    path = directory / audio_path(clip)
    samples = pcm(path, recording["sample_rate"], clip["end_frame"] - clip["start_frame"])
    return checked(samples, clip["pcm_sha256"], path)


def build(data, originals, directory):
    for r in data["recordings"]:
        path = originals / r["file"]
        checked(path.read_bytes(), r["sha256"], path)
        for c in r["clips"]:
            output = directory / audio_path(c)
            samples = pcm(path, r["sample_rate"], r["frames"], c["start_frame"], c["end_frame"])
            checked(samples, c["pcm_sha256"], c["id"])
            if output.exists():
                clip_audio(directory, r, c)
                continue
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
                staged = Path(tmp) / "clip.wav"
                with wave.open(str(staged), "wb") as wav:
                    wav.setparams((1, 2, r["sample_rate"], 0, "NONE", "not compressed"))
                    wav.writeframes(samples)
                staged.replace(output)


def add(catalog, original, review):
    """Add one reviewed recording, publishing its catalog entry after verifying the clips."""
    if "parts" in json.loads(catalog.read_bytes()):
        raise ValueError("Append to an individual catalog, then refresh the multipart index")
    with wave.open(str(original)) as wav:
        rate, frames = wav.getframerate(), wav.getnframes()
    r = {key: review[key] for key in ("id", "source", "recorded_utc", "frequency_khz", "usage")}
    if "channel" in review:
        r["channel"] = review["channel"]
    for key in ("license", "source_url", "sending_style", "conditions", "audio_notes", "activity_context"):
        if key in review:
            r[key] = review[key]
    r.update(file=original.name, sha256=digest(original.read_bytes()), sample_rate=rate, frames=frames, clips=[])
    for label in review["clips"]:
        first, end = label["start_frame"], label["end_frame"]
        if type(first) is not int or type(end) is not int or not 0 <= first < end <= frames:
            raise ValueError(f"Invalid sample bounds: {first}, {end}")
        samples = pcm(original, rate, frames, first, end)
        clip = dict(id=f"{r['id']}-{first}", start_frame=first, end_frame=end,
                    pcm_sha256=digest(samples), text=label["text"])
        for key in ("sending_style", "conditions", "activity", "measurements"):
            if key in label:
                clip[key] = label[key]
        r["clips"].append(clip)

    lock = catalog.with_suffix(".lock")
    lock.mkdir()
    try:
        data = corpus(catalog)
        if any(old["file"] == r["file"] or old["sha256"] == r["sha256"] for old in data["recordings"]):
            raise ValueError("This source recording is already in the catalog")
        data["recordings"].append(r)
        validate(data)
        build({"recordings": [r]}, original.parent, catalog.parent)
        with tempfile.TemporaryDirectory(dir=catalog.parent) as tmp:
            staged = Path(tmp) / "catalog"
            staged.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            staged.replace(catalog)
    finally:
        lock.rmdir()


def export(catalog, data, target):
    if target.exists():
        raise ValueError(f"Choose a new directory for the benchmark bundle: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "bundle"
        (stage / "audio").mkdir(parents=True)
        db = sqlite3.connect(stage / "corpus.sqlite3")
        try:
            db.executescript("""
                CREATE TABLE recordings(id TEXT PRIMARY KEY, file TEXT, sha256 TEXT, recorded_utc TEXT,
                                        frequency_khz REAL, sample_rate INTEGER, frames INTEGER, source TEXT,
                                        usage TEXT, channel_json TEXT, activity_context TEXT, context_source TEXT);
                CREATE TABLE clips(id TEXT PRIMARY KEY, recording_id TEXT REFERENCES recordings(id),
                                   start_frame INTEGER, end_frame INTEGER, pcm_sha256 TEXT, audio TEXT, text TEXT,
                                   activity TEXT, activity_basis TEXT, activity_evidence TEXT,
                                   sending_style TEXT, conditions_json TEXT);
                CREATE TABLE synthetic_derivations(recording_id TEXT PRIMARY KEY REFERENCES recordings(id),
                                    parent_recording_id TEXT, parent_clip_id TEXT, parent_pcm_sha256 TEXT,
                                    transform TEXT, derivation_json TEXT);
                CREATE TABLE synthetic_clip_qa(clip_id TEXT PRIMARY KEY REFERENCES clips(id), qa_json TEXT);
            """)
            fields = ", ".join(f"{key} {kind}" for key, kind in MEASURE_FIELDS.items())
            db.execute(f"CREATE TABLE clip_measurements(clip_id TEXT PRIMARY KEY REFERENCES clips(id), {fields})")
            parameters = ", ".join(":" + key for key in MEASURE_FIELDS)
            with (stage / "inputs.jsonl").open("w", encoding="utf-8", newline="\n") as inputs:
                for r in data["recordings"]:
                    db.execute("INSERT INTO recordings VALUES (:id,:file,:sha256,:recorded_utc,"
                               ":frequency_khz,:sample_rate,:frames,:source,:usage,:channel_json,:context,:context_source)",
                               dict(r, channel_json=json.dumps(r["channel"]) if "channel" in r else None,
                                    context=r.get("activity_context", {}).get("type"),
                                    context_source=r.get("activity_context", {}).get("source")))
                    if r.get("synthetic"):
                        origin = r["derivation"]
                        db.execute("INSERT INTO synthetic_derivations VALUES (:recording_id,:parent_recording_id,"
                                   ":parent_clip_id,:parent_pcm_sha256,:transform,:derivation_json)",
                                   dict(origin, recording_id=r["id"], derivation_json=json.dumps(origin)))
                    for c in r["clips"]:
                        clip_audio(catalog.parent, r, c)
                        audio = audio_path(c).as_posix()
                        shutil.copyfile(catalog.parent / audio, stage / audio)
                        inputs.write(json.dumps({"id": c["id"], "audio": audio}) + "\n")
                        activity = c.get("activity", {})
                        db.execute("INSERT INTO clips VALUES (:id,:recording_id,:start_frame,:end_frame,"
                                   ":pcm_sha256,:audio,:text,:activity_type,:basis,:evidence,:style,:tags)",
                                   dict(c, recording_id=r["id"], audio=audio, activity_type=activity.get("type"),
                                        basis=activity.get("basis"), evidence=activity.get("evidence"),
                                        style=c.get("sending_style", r.get("sending_style", "unclassified")),
                                        tags=json.dumps(c.get("conditions", r.get("conditions", ["unclassified"])))))
                        if "measurements" in c:
                            values = {key: c["measurements"].get(key) for key in MEASURE_FIELDS}
                            db.execute(f"INSERT INTO clip_measurements VALUES (:clip_id, {parameters})",
                                       dict(values, clip_id=c["id"]))
                        if r.get("synthetic") and "qa" in c:
                            db.execute("INSERT INTO synthetic_clip_qa VALUES (?,?)", (c["id"], json.dumps(c["qa"])))
            db.commit()
        finally:
            db.close()
        if "parts" in json.loads(catalog.read_bytes()):
            # The portable bundle must still work away from the repository.
            with (stage / "corpus.json").open("w", encoding="utf-8", newline="\n") as stream:
                json.dump(data, stream, separators=(",", ":"))
                stream.write("\n")
        else:
            shutil.copyfile(catalog, stage / "corpus.json")
        shutil.copyfile(__file__, stage / "benchmark.py")
        stage.rename(target)


def run_decoder(catalog, data, command, output):
    if not command or not any("{wav}" in arg for arg in command):
        raise ValueError("Include {wav} in the external command")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / "output.jsonl"
        with staged.open("w", encoding="utf-8", newline="\n") as stream:
            for r in data["recordings"]:
                for c in r["clips"]:
                    clip_audio(catalog.parent, r, c)
                    path = (catalog.parent / audio_path(c)).resolve()
                    args = [arg.replace("{wav}", str(path)) for arg in command]
                    run = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
                    if run.returncode:
                        raise ValueError(f"Decoder failed on {c['id']} (exit {run.returncode}): {run.stderr.strip()}")
                    stream.write(json.dumps({"id": c["id"], "text": run.stdout.strip()}) + "\n")
        staged.replace(output)


def predictions(path):
    result = {}
    for n, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        row = json.loads(line)
        if row["id"] in result or not isinstance(row["text"], str):
            raise ValueError(f"Duplicate ID or invalid transcript on prediction line {n}")
        result[row["id"]] = row["text"]
    return result


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        nxt = [i]
        for j, other in enumerate(b, 1):
            nxt.append(min(row[j] + 1, nxt[-1] + 1, row[j - 1] + (char != other)))
        row = nxt
    return row[-1]


def normalize(text):
    return " ".join(text.upper().split()).replace("=", "<BT>").replace("+", "<AR>")


def symbols(text):
    return re.findall(r"<[A-Z]+>|[^ ]", text)


def score_text(reference, prediction):
    ref, hyp = normalize(reference), normalize(prediction)
    keys, decoded = symbols(ref), symbols(hyp)
    return dict(edits=distance(ref, hyp), characters=len(ref),
                symbol_edits=distance(keys, decoded), symbols=len(keys))


def score(data, guesses):
    expected = {c["id"] for r in data["recordings"] for c in r["clips"]}
    if guesses.keys() != expected:
        missing = sorted(expected - guesses.keys())
        extra = sorted(guesses.keys() - expected)
        raise ValueError(f"Prediction IDs differ. Missing {missing}. Unexpected {extra}")
    totals = dict(edits=0, characters=0, symbol_edits=0, symbols=0)
    groups = {"sending_style": {}, "condition": {}, "activity": {}}
    rows = []
    for r in data["recordings"]:
        for c in r["clips"]:
            counts = score_text(c["text"], guesses[c["id"]])
            for metric, value in counts.items():
                totals[metric] += value
            style = c.get("sending_style", r.get("sending_style", "unclassified"))
            conditions = c.get("conditions", r.get("conditions", ["unclassified"]))
            activity = c.get("activity", {}).get("type", "unknown")
            for category, tags in (("sending_style", [style]), ("condition", set(conditions)), ("activity", [activity])):
                for tag in sorted(tags):
                    group = groups[category].setdefault(tag, dict(clips=0, **dict.fromkeys(totals, 0)))
                    group["clips"] += 1
                    for metric, value in counts.items():
                        group[metric] += value
            rows.append(dict(id=c["id"], **counts))
    if not rows:
        raise ValueError("The corpus contains no scored clips")
    fingerprint = digest(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())
    for group in [totals, *(group for category in groups.values() for group in category.values())]:
        group["cer"] = group["edits"] / group["characters"]
        group["symbol_error_rate"] = group["symbol_edits"] / group["symbols"]
    return dict(corpus_sha256=fingerprint, clips=rows, groups=groups, **totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    commands = parser.add_subparsers(dest="command", required=True)
    adding = commands.add_parser("add", help="Append a reviewed recording and extract its WAV clips")
    adding.add_argument("original", type=Path)
    adding.add_argument("review", type=Path, help="Recording metadata and frame-aligned transcripts in JSON")
    commands.add_parser("build", help="Extract labeled WAVs from verified originals").add_argument("originals", type=Path)
    commands.add_parser("export", help="Create a portable benchmark bundle").add_argument("directory", type=Path)
    runner = commands.add_parser("run", help="Run a WAV-to-text command once per clip")
    runner.add_argument("output", type=Path)
    runner.add_argument("decoder", nargs=argparse.REMAINDER, help="Command arguments including {wav}")
    scoring = commands.add_parser("score", help="Evaluate a decoder's JSONL transcripts")
    scoring.add_argument("predictions", type=Path)
    scoring.add_argument("--json", action="store_true")
    scoring.add_argument("--groups", action="store_true", help="Print scores by activity, sending style and condition")
    args = parser.parse_args()
    try:
        data = corpus(args.catalog)
        if args.command == "add":
            add(args.catalog, args.original, json.loads(args.review.read_text(encoding="utf-8-sig")))
        elif args.command == "build":
            build(data, args.originals, args.catalog.parent)
        elif args.command == "run":
            run_decoder(args.catalog, data, args.decoder, args.output)
        elif args.command == "export":
            export(args.catalog, data, args.directory)
        else:
            report = score(data, predictions(args.predictions))
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(f"{len(report['clips'])} clips, corpus {report['corpus_sha256']}")
                print(f"{report['edits']}/{report['characters']} character edits ({report['cer']:.2%} CER)")
                print(f"{report['symbol_edits']}/{report['symbols']} keyed symbol edits "
                      f"({report['symbol_error_rate']:.2%})")
                if args.groups:
                    for category, groups in report["groups"].items():
                        for tag, group in sorted(groups.items()):
                            print(f"{category} {tag} | {group['clips']} clips | "
                                  f"{group['edits']}/{group['characters']} character edits ({group['cer']:.2%} CER)")
    except (ValueError, OSError, KeyError, wave.Error) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
