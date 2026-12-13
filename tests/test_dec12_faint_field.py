"""The weak-copy extension must never make a missing read disappear."""

import json

import pytest

from benchmarks.cw.review.dec12.coverage import read_line
from benchmarks.cw.review.dec12.direct_review import LEDGERS, outcome
from benchmarks.cw.review.dec12.faint_field import calibration, collect
from benchmarks.cw.review.dec12.independent_copy import batch_jobs, chunks
from benchmarks.cw.review.dec12.publish import audit_stages, reviewed_exclusions
from benchmarks.cw.review.dec12.survey import ROOT, digest


def test_both_simulation_cycles_and_locked_models():
    calibration(ROOT / "faint-veto.json", ROOT / "faint-check.json")
    record = json.loads((ROOT / "faint-check.json").read_bytes())
    assert record["first_seed"] == 796359
    counts = record["measurements"]["retained"]
    assert (counts["keyed"]["accepted"], counts["keyed"]["verified"]) == (2703, 2696)
    assert counts["negative"].get("detected", 0) == 0
    assert counts["weak"]["accepted"] == counts["weak"]["verified"] == 162
    assert record["freeze"]["passes"] == [
        "246d83e0507f3f14a9cbbda4b3551857e79efb5141fa66f918331e7de090f8be",
        "6b2f8249e2214ba7bf775268cd17c0924eb49c463f6e5349a337de989c36aee4",
    ]


def test_rejected_windows_are_retained(tmp_path):
    a = dict(id="first", attempts=[2, 3], reasons={"gap": 2}, agreed=[{"keys": [1, 2]}])
    b = dict(id="second", attempts=[0, 0], reasons={}, agreed=[])
    keep = [dict(id=row["id"], scores=[], agreed=[]) for row in [a, b]]
    files = [tmp_path / (label + ".gz") for label in ["raw", "final"]]
    proposed, final, failed = collect(zip([a, b], keep, strict=True), *files)
    assert proposed["keys"] == 2 and not final["keys"]
    assert proposed["windows"] == final["windows"] == 2 and failed["gap"] == 2
    assert list(read_line(files[0])) == [a, b] and list(read_line(files[1])) == keep
    with pytest.raises(ValueError, match="identifier"):
        collect([(a, keep[1])], *files)


def test_ordered_batch_buffer():
    class Token:
        def __init__(self, row):
            self.row = row

        def result(self):
            return self.row

    class Pool:
        def submit(self, func, row):
            return Token(row)

    data = list(range(47))
    results = list(batch_jobs(Pool(), chunks(data, 5), 3))
    assert [j for n, row in results for j in row] == data
    assert sum(n for n, _ in results) == 47


def test_all_drift_readings_sealed():
    sections = ["hdsdr", "historical", "hdsdr-extra", "hdsdr-sweeps", "historical-sweeps"]
    path, count = reviewed_exclusions(ROOT, audit_stages(sections))
    assert count == 75 and path.parent.name == "spot5"
    assert audit_stages(sections[:2]) == ["spot"]
    with pytest.raises(ValueError):
        audit_stages(sections[-2:])
    for label, expected in [("spot4", 58), ("spot5", 10)]:
        source = ROOT / label
        audit = json.loads((source / "audit.json").read_bytes())
        selection = json.loads((source / "selection.json").read_bytes())
        assert audit["ledgers"] == LEDGERS[label]
        assert len(audit["clips"]) == len(selection["ids"]) == expected
        assert selection["key"] == audit["key"]
        assert set(selection["ids"]) == {r["anonymous"] for r in audit["clips"]}
        for name, code in LEDGERS[label].items():
            assert digest(source / (name + ".jsonl")) == code
        assert all(r["split"] == "train" for r in audit["clips"] if r["decision"] != "confirmed")


def test_direct_requires_confidence_and_full_agreement():
    c = dict(id="dummy", text="ET")
    a = dict(text="ET", ok=True, evidence="two marks")
    assert outcome(c, a, a)[0] == "confirmed"
    assert outcome(c, a, dict(a, ok=False))[0] == "uncertain"
    with pytest.raises(ValueError):
        outcome(c, a, dict(a, evidence=""))
    with pytest.raises(KeyError):
        outcome(c, a, dict(a, text="E T"))
