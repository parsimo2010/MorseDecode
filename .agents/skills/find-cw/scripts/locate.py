"""Coordinator only. Locate a blind WAV sample in this survey, preserving every matching interval."""

import argparse
import gzip
import json
import math
from pathlib import Path


def locate(pack, alias, j, tone=None):
    alias = Path(alias).stem.lower()
    if not alias or any(x not in "0123456789abcdef" for x in alias):
        raise ValueError("Use the WAV stem or a unique prefix.")
    sources = {s["sha256"]: s for s in json.loads((pack / "captures.json").read_bytes())}
    hits = []
    with gzip.open(pack / "survey.jsonl.gz") as f:
        for line in f:
            row = json.loads(line)
            for c in row["channels"]:
                if c["id"].startswith(alias):
                    hits.append((row, c))
    ids = {c["id"] for row, c in hits}
    if len(ids) != 1:
        raise ValueError(f"Matched {len(ids)} distinct WAVs. Supply a unique stem.")
    result = []
    for row, c in hits:
        src = sources[row["sha256"]]
        start, stop = row["bounds"]
        if not 0 <= j < (stop - start) // 6:
            raise ValueError("Sample index outside this clip.")
        if tone is not None and not math.isfinite(tone):
            raise ValueError("Tone must be finite.")
        index = start + 6 * j
        native = index * src["rate"]
        freq = row["center"] + c["k"] / row["n"]
        result.append(
            dict(
                id=c["id"],
                file=src["file"],
                sha256=row["sha256"],
                stream=row["stream"],
                search=c["search"],
                bounds_48k=row["bounds"],
                tile_48k=row["tile"],
                in_core=row["tile"][0] <= index < row["tile"][1],
                review_sample=j,
                seconds_from_start=index / 48000,
                native_frame=(native // 48000 if native % 48000 == 0 else native / 48000),
                slice_center_hz=row["center"],
                k=c["k"],
                n=row["n"],
                nominal_offset_hz=freq,
                target_pitch_hz=c["pitch"],
                measured_tone_hz=tone,
                estimated_offset_hz=None if tone is None else freq + (tone - c["pitch"]),
                reported_source_center_hz=src.get("center_hz"),
            )
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("alias", help="Full WAV name, stem, or unique hash prefix")
    parser.add_argument("j", type=int, help="Zero-based 8 kHz review sample")
    parser.add_argument("--tone", type=float, help="Measured tone in Hz at that location")
    print(json.dumps(locate(**vars(parser.parse_args())), indent=2))
