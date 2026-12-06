"""Check that a decoder outside the repository can replay and score the corpus."""

import json
import sqlite3
import subprocess
import sys

import numpy as np
import pytest
from scipy import signal

from benchmarks.cw import benchmark


def test_portable_export_and_external_predictions(tmp_path):
    data = benchmark.corpus()
    bundle = tmp_path / "external"
    benchmark.export(benchmark.CATALOG, data, bundle)
    with sqlite3.connect(bundle / "corpus.sqlite3") as db:
        labels = dict(db.execute("SELECT id, text FROM clips"))
        db.row_factory = sqlite3.Row
        measured = {row["clip_id"]: row for row in db.execute("SELECT * FROM clip_measurements")}
        activity = dict(db.execute("SELECT id, activity FROM clips"))
        for recording in data["recordings"]:
            for clip in recording["clips"]:
                row = measured[clip["id"]]
                assert {k: row[k] for k in benchmark.MEASURE_FIELDS if row[k] is not None} == clip["measurements"]
                assert activity[clip["id"]] == clip["activity"]["type"]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    inputs = [json.loads(line) for line in (bundle / "inputs.jsonl").read_text().splitlines()]
    assert {row["id"] for row in inputs} == labels.keys()
    assert all(set(row) == {"id", "audio"} and (bundle / row["audio"]).is_file() for row in inputs)
    guesses = tmp_path / "output.jsonl"
    guesses.write_text("".join(json.dumps({"id": key, "text": value.lower().replace("<bt>", "=")}) + "\n"
                               for key, value in reversed(labels.items())))
    result = subprocess.run([sys.executable, "benchmark.py", "score", str(guesses), "--json"],
                            cwd=bundle, check=True, capture_output=True, text=True)
    report = json.loads(result.stdout)
    assert report["edits"] == report["symbol_edits"] == 0
    assert len(report["clips"]) == len(labels)
    with pytest.raises(ValueError, match="Missing"):
        benchmark.score(data, {})
    with guesses.open("a") as output:
        output.write(json.dumps({"id": inputs[0]["id"], "text": ""}) + "\n")
    with pytest.raises(ValueError, match="Duplicate"):
        benchmark.predictions(guesses)


def test_empty_copy_and_spacing_metrics():
    data = {"recordings": [{"sending_style": "paddle", "conditions": ["qrm"],
                            "clips": [{"id": "a", "text": "I <BT>", "conditions": ["qrm", "qsb"]},
                                      {"id": "b", "text": "ES"}]}]}
    result = benchmark.score(data, {"a": "i=", "b": ""})
    assert (result["edits"], result["characters"]) == (3, 8)
    assert (result["symbol_edits"], result["symbols"]) == (2, 4)
    assert result["groups"]["sending_style"]["paddle"]["edits"] == 3
    assert result["groups"]["condition"]["qrm"]["clips"] == 2
    assert result["groups"]["condition"]["qsb"]["clips"] == 1

def test_synthetic_lineage_audio_and_export(tmp_path):
    catalog = benchmark.HERE / "synthetic" / "corpus.json"
    derivatives = benchmark.corpus(catalog)
    parents = {clip["id"]: (r, clip) for r in benchmark.corpus()["recordings"] for clip in r["clips"]}
    for r in derivatives["recordings"]:
        assert r["synthetic"] is True
        origin = r["derivation"]
        parent, clip = parents[origin["parent_clip_id"]]
        assert (r["usage"], origin["parent_recording_id"], origin["parent_pcm_sha256"]) == (
            parent["usage"], parent["id"], clip["pcm_sha256"])
        for child in r["clips"]:
            assert child["text"] == clip["text"]
            assert child["id"] not in parents

    # Export verifies every child's PCM and copies its WAV into a standalone bundle.
    bundle = tmp_path / "derivatives"
    benchmark.export(catalog, derivatives, bundle)
    with sqlite3.connect(bundle / "corpus.sqlite3") as db:
        rows = dict(db.execute("SELECT recording_id, derivation_json FROM synthetic_derivations"))
    assert rows == {r["id"]: json.dumps(r["derivation"]) for r in derivatives["recordings"]}
    assert benchmark.corpus(bundle / "corpus.json") == derivatives


def test_added_stations_are_audible_inside_the_parent_receiver_passband():
    directory = benchmark.HERE / "synthetic"
    parents = {c["id"]: (r, c) for r in benchmark.corpus()["recordings"] for c in r["clips"]}
    variants = {(r["derivation"]["parent_clip_id"], r["derivation"]["transform"]): r
                for r in benchmark.corpus(directory / "corpus.json")["recordings"]}

    def unscaled_mix(recording):
        clip = recording["clips"][0]
        pcm = benchmark.clip_audio(directory, recording, clip)
        return np.frombuffer(pcm, "<i2") / clip["qa"]["common_pcm_gain"]

    for (parent_id, transform), recording in variants.items():
        if not transform.startswith("qrm-"):
            continue
        parent, clip = parents[parent_id]
        control = (unscaled_mix(variants[parent_id, "noise-4db"]) if transform == "qrm-weak"
                   else np.frombuffer(benchmark.clip_audio(benchmark.HERE, parent, clip), "<i2"))
        added = unscaled_mix(recording) - control
        frequency, density = signal.welch(added, recording["sample_rate"], nperseg=2048, nfft=8192)
        channel = parent["channel"]
        center = channel.get("filter_center_audio_hz", channel["tone_hz"])
        in_band = (abs(frequency - center) <= channel["filter_hz"] / 2) & (frequency >= 400) & (frequency <= 1000)
        assert density[in_band].sum() > 0.99 * density.sum(), recording["id"]
        expected = recording["derivation"]["parameters"]["competitor_hz"]
        assert abs(frequency[np.argmax(density)] - expected) < 2, recording["id"]


def test_add_extract_and_run_external_command(tmp_path):
    catalog = tmp_path / "corpus.json"
    catalog.write_text('{"version":1,"recordings":[]}')
    recording = benchmark.corpus()["recordings"][0]
    original = benchmark.HERE / benchmark.audio_path(recording["clips"][0])
    review = dict(id="test-source", source="Test receiver", recorded_utc=recording["recorded_utc"],
                  frequency_khz=7000, usage="holdout",
                  clips=[dict(start_frame=100, end_frame=201, text="I")])
    benchmark.add(catalog, original, review)
    data = benchmark.corpus(catalog)
    entry = data["recordings"][0]
    assert benchmark.clip_audio(tmp_path, entry, entry["clips"][0]) == benchmark.pcm(
        original, entry["sample_rate"], entry["frames"], 100, 201)
    with pytest.raises(ValueError, match="already"):
        benchmark.add(catalog, original, review)
    command = [sys.executable, "-c", "import wave,sys; print(wave.open(sys.argv[1]).getnframes())", "{wav}"]
    output = tmp_path / "predictions.jsonl"
    benchmark.run_decoder(catalog, data, command, output)
    assert benchmark.predictions(output) == {"test-source-100": "101"}
    with pytest.raises(ValueError, match="Decoder failed"):
        benchmark.run_decoder(catalog, data, [sys.executable, "-c", "raise SystemExit(1)", "{wav}"], output)
    assert benchmark.predictions(output) == {"test-source-100": "101"}
