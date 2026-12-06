"""Recreate the anonymous RF review audio from each original receive recording."""
import argparse
import gzip
import hashlib
import json
import wave
from pathlib import Path

from benchmarks.cw.find_candidates import open_capture, render
from benchmarks.cw import benchmark
from morse_decode.wideband import sha256, write_audio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--verify-scored", action="store_true", help="Compare accepted trims with the published PCM")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    with gzip.open(root / "review-packs.jsonl.gz", "rt", encoding="utf8") as f:
        rows = [json.loads(line) for line in f]
    gaps = json.loads((root / "web-gaps.json").read_text(encoding="utf8"))
    by_id = {r["id"]: r for r in benchmark.corpus()["recordings"]}
    originals = {r["file"]: r["sha256"] for r in json.loads(
        (root / "coverage.json").read_text(encoding="utf8"))}
    captures = {}
    for name in sorted({r["file"] for r in rows} | {by_id[g["recording_id"]]["file"] for g in gaps}):
        path = args.captures / name
        if sha256(path) != originals[name]:
            raise ValueError(f"Capture hash mismatch for {name}")
        captures[name] = open_capture(path)
    args.destination.mkdir(parents=True, exist_ok=False)
    paths = {}
    for row in rows:
        folder = args.destination / str(row["batch"])
        folder.mkdir(exist_ok=True)
        wav = folder / (row["anon"] + ".wav")
        audio, _ = render(captures[row["file"]], row)
        write_audio(wav, audio)
        if hashlib.sha256(wav.read_bytes()).hexdigest() != row["wav_sha256"]:
            raise ValueError(f"WAV mismatch for {row['anon']}")
        paths[row["anon"]] = wav
    folder = args.destination / "web"
    folder.mkdir()
    for row in gaps:
        rec = by_id[row["recording_id"]]
        samples = benchmark.pcm(args.captures / rec["file"], rec["sample_rate"], rec["frames"],
                                row["first"], row["end"])
        path = folder / (row["id"] + ".wav")
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, rec["sample_rate"], 0, "NONE", "not compressed"))
            wav.writeframes(samples)
        benchmark.checked(path.read_bytes(), row["wav_sha256"], path)
        paths[row["id"]] = path
    print(f"Reproduced {len(paths)} anonymous WAVs from {len(captures)} originals")
    if args.verify_scored:
        clips = {c["id"]: (r, c) for r in by_id.values() for c in r["clips"]}
        count = 0
        with gzip.open(root / "decisions.jsonl.gz", "rt", encoding="utf8") as stream:
            for trial in map(json.loads, stream):
                with wave.open(str(paths[trial["trial"]])) as wav:
                    for cut in trial["clips"]:
                        rec, clip = clips[cut["id"]]
                        wav.setpos(cut["start_in_trial"])
                        raw = wav.readframes(cut["end_in_trial"] - cut["start_in_trial"])
                        if raw != benchmark.clip_audio(benchmark.HERE, rec, clip):
                            raise ValueError(f"Scored clip mismatch for {clip['id']}")
                        count += 1
        print(f"Verified {count} scored clips")


if __name__ == "__main__":
    main()
