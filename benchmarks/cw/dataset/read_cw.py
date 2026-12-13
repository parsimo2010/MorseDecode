"""Read the CW dataset without importing either decoder or running remote dataset code."""

import argparse
import hashlib
import io
import json
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf


def inside(root, path):
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("Path leaves the dataset")
    return target


def rows(root, table="clips", split="train", columns=None, filters=None, batch_size=64):
    """Stream rows in the requested partition. Only requested columns are read."""
    if split == "valid":
        split = "validation"
    folder = inside(Path(root), Path(table) / split)
    files = sorted(folder.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(folder)
    for f in files:
        if filters:
            batches = pq.read_table(
                f, columns=columns, filters=filters, use_threads=False
            ).to_batches(max_chunksize=batch_size)
        else:
            batches = pq.ParquetFile(f).iter_batches(
                batch_size=batch_size, columns=columns, use_threads=False
            )
        for batch in batches:
            yield from batch.to_pylist()


def read_wav(row):
    data = row["wav_bytes"]
    if data is None:
        raise FileNotFoundError("External recording. Use reconstruct.py and its upstream manifest.")
    if row.get("sha256") and hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError("Bad WAV file")
    with wave.open(io.BytesIO(data)) as f:
        n = f.getnframes()
        pcm = f.readframes(n)
        rate = f.getframerate()
        if (f.getnchannels(), f.getsampwidth(), len(pcm)) != (1, 2, 2 * n):
            raise ValueError("Expected mono 16-bit PCM")
        if (row.get("rate") or row.get("sample_rate") or rate) != rate:
            raise ValueError("Sampling rate mismatch")
        if row.get("pcm_sha256") and hashlib.sha256(pcm).hexdigest() != row["pcm_sha256"]:
            raise ValueError("PCM checksum mismatch")
        if row.get("start_frame") is not None and n != row["end_frame"] - row["start_frame"]:
            raise ValueError("Frame count mismatch")
        if row.get("frames") is not None and n != row["frames"]:
            raise ValueError("Duration mismatch")
    return np.frombuffer(pcm, dtype="<i2"), rate


@lru_cache(8)
def index(path):
    return {r["window_id"]: r for r in pq.read_table(path, use_threads=False).to_pylist()}


def read_window(root, row):
    if not row["distributed"]:
        raise FileNotFoundError("Use the provider master and reconstruct.py --windows")
    root = Path(root)
    item = index(inside(root, row["audio_index"]))[row["window_id"]]
    with inside(root, row["audio_part"]).open("rb") as f:
        f.seek(item["offset"])
        data = f.read(item["size"])
    pcm = decode(item, data)
    if len(pcm) != row["frames"]:
        raise ValueError("Window metadata disagrees with blob")
    return pcm, 8000


def decode(item, data):
    if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError("Corrupt FLAC object")
    pcm, rate = sf.read(io.BytesIO(data), dtype="int16")
    if rate != 8000 or pcm.shape != (item["frames"],):
        raise ValueError("Incorrect FLAC format")
    expected = hashlib.sha256(b"8000/2/" + pcm.astype("<i2", copy=False).tobytes()).hexdigest()
    if expected != item["window_id"]:
        raise ValueError("Decoded samples differ from reviewer input")
    return pcm


def save(dest, pcm, rate):
    with wave.open(str(dest), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        f.writeframes(pcm.astype("<i2", copy=False).tobytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--table",
        choices=["clips", "windows", "history", "sessions", "receivers", "auxiliary"],
        default="clips",
    )
    parser.add_argument("--split", default="train")
    parser.add_argument("--id")
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    column = {
        "clips": "clip_id",
        "history": "trial_id",
        "sessions": "case_id",
        "auxiliary": "item_id",
    }.get(a.table, "window_id")
    filters = [(column, "=", a.id)] if a.id else [("distributed", "=", True)]
    if a.table == "clips" and not a.id:
        filters.append(("verified", "=", True))
    row = next(rows(a.root, a.table, a.split, filters=filters), None)
    if row is None:
        parser.error("No matching row in this partition")
    print(
        json.dumps(
            {k: row[k] for k in row if k != "wav_bytes" and not k.endswith("_json")},
            ensure_ascii=False,
            indent=2,
        )
    )
    if a.out:
        if a.out.exists():
            parser.error("Choose a new output file")
        x, sr = read_window(a.root, row) if a.table == "windows" else read_wav(row)
        save(a.out, x, sr)
