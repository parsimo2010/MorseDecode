"""Create a queryable SQLite index without copying waveform blobs."""

import argparse
import json
import sqlite3
from pathlib import Path

import pyarrow.parquet as pq

DDL = """
CREATE TABLE recordings(
 source_id TEXT PRIMARY KEY, recording TEXT UNIQUE, license_id TEXT, credit TEXT,
 sample_rate INTEGER, center_hz REAL, mode TEXT, start_utc TEXT, frames INTEGER);
CREATE TABLE clips(
 id INTEGER PRIMARY KEY, clip_id TEXT UNIQUE, source_id TEXT REFERENCES recordings,
 recording TEXT, license_id TEXT, split TEXT, start_s REAL, end_s REAL,
 rf_hz REAL, offset_hz REAL, af_hz REAL, tone_hz REAL, filter_hz REAL,
 character_wpm REAL, snr_250hz_db REAL, dit_ms REAL, dit_mark_ms REAL, dah_mark_ms REAL,
 element_gap_ms REAL, letter_gap_ms REAL, word_gap_ms REAL, element_jitter_pct REAL,
 dah_dit_ratio REAL, verified INTEGER, status TEXT, text TEXT, proposed_text TEXT,
 window_id TEXT, pack TEXT, start_frame INTEGER, end_frame INTEGER, pcm_sha256 TEXT,
 parquet_path TEXT, row_number INTEGER);
CREATE TABLE marks(
 clip INTEGER REFERENCES clips, symbol_index INTEGER, mark_index INTEGER,
 kind TEXT, start_us INTEGER, end_us INTEGER, gap_before_us INTEGER,
 PRIMARY KEY(clip,symbol_index,mark_index)) WITHOUT ROWID;
CREATE INDEX timeline ON clips(source_id,start_s,rf_hz);
CREATE INDEX windows ON clips(pack,window_id);
CREATE VIEW training AS SELECT * FROM clips WHERE split='train' AND verified=1;
"""


def build(base, path):
    if path.exists():
        raise FileExistsError(path)
    manifest = json.loads((base / "manifests/recordings.json").read_bytes())
    src = {r["source_id"]: r for r in manifest["recordings"]}
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(DDL)
        for r in src.values():
            conn.execute(
                "INSERT INTO recordings VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    r["source_id"],
                    r["file"],
                    r["rights"],
                    r["credit"],
                    r["rate"],
                    r.get("center_hz"),
                    r["mode"],
                    r.get("start_utc"),
                    r["frames"],
                ),
            )
        cols = [r[1] for r in conn.execute("PRAGMA table_info(clips)")][1:-2]
        sql = "INSERT INTO clips VALUES(NULL," + ",".join(["?"] * (len(cols) + 2)) + ")"
        for part in sorted((base / "clips").glob("*/*.parquet")):
            rel = part.relative_to(base).as_posix()
            n = 0
            for b in pq.ParquetFile(part).iter_batches(
                columns=cols + ["guide_json"], batch_size=1024
            ):
                marks = []
                for r in b.to_pylist():
                    source = src[r["source_id"]]
                    if (source["rights"], source["file"]) != (r["license_id"], r["recording"]):
                        raise ValueError("Source mismatch")
                    cur = conn.execute(sql, tuple(r[k] for k in cols) + (rel, n))
                    n += 1
                    guide = json.loads(r["guide_json"] or "null")
                    if not guide:
                        continue
                    if not guide.get("relative"):
                        raise ValueError("Nonrelative keying interval")
                    last = None
                    for i, symbol in enumerate(guide["edges"]):
                        for j, (start, end, kind) in enumerate(symbol):
                            a, z = round(start * 1e6), round(end * 1e6)
                            marks.append(
                                (
                                    cur.lastrowid,
                                    i,
                                    j,
                                    kind,
                                    a,
                                    z,
                                    None if last is None else a - last,
                                )
                            )
                            last = z
                conn.executemany("INSERT INTO marks VALUES(?,?,?,?,?,?,?)", marks)
        conn.commit()
        if conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite validation failed")
        return {
            k: conn.execute("SELECT count(*) FROM " + k).fetchone()[0]
            for k in ("recordings", "clips", "marks", "training")
        }
    finally:
        conn.close()


def clip_bytes(root, db_row):
    p = (root / db_row["parquet_path"]).resolve()
    if not p.is_relative_to(root.resolve()):
        raise ValueError("Bad clip location")
    pf = pq.ParquetFile(p)
    pos = db_row["row_number"]
    for group in range(pf.num_row_groups):
        n = pf.metadata.row_group(group).num_rows
        if pos < n:
            row = (
                pf.read_row_group(group, columns=["clip_id", "wav_bytes"])
                .slice(pos, 1)
                .to_pylist()[0]
            )
            if row["clip_id"] != db_row["clip_id"]:
                raise ValueError("Changed ordering")
            return row["wav_bytes"]
        pos -= n
    raise ValueError("Missing row")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    print(build(args.root, args.output))
