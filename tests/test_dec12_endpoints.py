"""Preserve a literal copy through deduplication, clip extraction, measurement and SQLite export."""

import json
import sqlite3
from collections import Counter
from io import BytesIO

import pytest

from benchmarks.cw import benchmark, fetch_audio
from benchmarks.cw.review.dec12.consensus import examine
from benchmarks.cw.review.dec12.coverage import compressed, write_line
from benchmarks.cw.review.dec12.extract import annotate, digest_list
from benchmarks.cw.review.dec12.publish import database, index, install, package, write
from benchmarks.cw.review.dec12.resolve import Timeline, review_group
from benchmarks.cw.review.dec12.survey import digest
from tests.test_dec12_consensus import paired


def test_duplicates_and_clocked_wav_export(tmp_path):
    a, b, duration, path = paired(tmp_path)
    first = examine(a, b, duration, path)
    sha = "8" * 64
    c = dict(
        id=a["id"],
        source=sha,
        pack="primary",
        search="primary",
        split="train",
        tuning=-675,
        k=-675 * 4,
        n=4,
        center=0,
        stream=0,
        first=96000,
        stop=96000 + round(8000 * duration) * 6,
        lo=96000,
        hi=96000 + round(8000 * duration) * 6,
        gain=30000,
        width=450,
    )
    selection = BytesIO()
    journal = BytesIO()
    stats = Counter()
    timeline = Timeline([])
    for ref in ("first", "alternate"):
        review_group(
            dict(channel=c, group=first["agreed"][0], ref=ref), timeline, selection, journal, stats
        )
    assert stats["clips"] == 1 and stats["repeat"] == 4 and stats["accepted_keys"] == 4
    record = json.loads(selection.getvalue())
    directory = tmp_path / "audio"
    directory.mkdir()
    src = dict(
        file="example.wav",
        rate=48000,
        center_hz=14040000,
        frames=480000,
        sha256=sha,
        mode="iq",
        start_utc="2026-12-12T12:00:00Z",
        partition=[[0, 480000, "train"]],
    )
    r, notes = annotate((src, [record], path, directory))
    c = r["clips"][0]
    assert c["measurements"]["alignment"] == "reviewed-marks"
    assert c["measurements"]["measured_marks"] == 19
    assert notes[0]["guide"]["edges"][0][0][0] > 0
    assert r["recorded_utc"] == "2026-12-12T12:00:02+00:00"
    catalog = tmp_path / "corpus.json"
    catalog.write_text(json.dumps(dict(version=1, recordings=[r])))
    benchmark.export(catalog, benchmark.corpus(catalog), tmp_path / "portable")
    with sqlite3.connect(tmp_path / "portable/corpus.sqlite3") as db:
        assert db.execute("SELECT text FROM clips").fetchall() == [("Q7 X?",)]
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # Round-trip the same cut through a compressed, offline GitHub release asset.
    for name, value in (("catalog", r), ("evidence", notes[0])):
        with compressed(tmp_path / (name + ".jsonl.gz")) as stream:
            write_line(stream, value)
    write(
        tmp_path / "lock.json",
        dict(
            catalog=digest(tmp_path / "catalog.jsonl.gz"),
            evidence=digest(tmp_path / "evidence.jsonl.gz"),
            pcm=digest_list([c["pcm_sha256"]]),
        ),
    )
    cache = tmp_path / "cache"
    package(tmp_path, "trial", cache)
    root = tmp_path / "checkout"
    part = install(tmp_path, "trial", root, local_audio=False)
    (part.parent / "trial-audio.json").write_bytes((cache / "trial-audio.json").read_bytes())
    write(root / "corpus.json", dict(version=1, recordings=[]))
    index(root, ["trial"], "expanded.json")
    merged = root / "expanded.json"
    assert benchmark.corpus(merged) == benchmark.corpus(catalog)
    with pytest.raises(FileNotFoundError):
        fetch_audio.fetch(merged, cache, verify_only=True)
    assert fetch_audio.fetch(merged, cache, offline=True) == 1
    assert fetch_audio.fetch(merged, cache, verify_only=True) == 1
    database(merged, tmp_path / "standalone")
    assert benchmark.corpus(tmp_path / "standalone/corpus.json") == benchmark.corpus(catalog)
    clip = root / benchmark.audio_path(c)
    payload = clip.read_bytes()
    clip.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
    with pytest.raises(ValueError, match="audio content"):
        fetch_audio.fetch(merged, cache, verify_only=True)
    part.write_bytes(b"changed")
    with pytest.raises(ValueError, match="SHA-256"):
        benchmark.corpus(merged)
