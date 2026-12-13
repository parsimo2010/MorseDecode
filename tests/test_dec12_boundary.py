import json

import pytest

from benchmarks.cw.review.dec12.boundary_spot import LOCK, SPOT, adjudicate
from benchmarks.cw.review.dec12.publish import reviewed_exclusions
from benchmarks.cw.review.dec12.survey import digest


def test_conflict_requires_two_complete_confirmations():
    task = dict(kind="gap", earlier=dict(space=False), second=dict(code="..", offset=1, space=True))
    codes = ["-", ".."]
    ok = dict(kind="word", left="-", right="..", inside="", evidence="7 units", ok=True)
    assert adjudicate(task, [ok, ok.copy()], codes) == "confirmed"
    assert adjudicate(task, [ok, dict(ok, left="--")], codes) == "conflict"
    assert adjudicate(task, [ok, dict(ok, ok=False)], codes) == "uncertain"
    assert adjudicate(task, [ok, dict(ok, kind="letter")], codes) == "conflict"
    with pytest.raises(ValueError):
        adjudicate(task, [ok], codes)
    with pytest.raises(ValueError):
        adjudicate(task, [ok, ok], ["-", "."])
    task = dict(kind="pulse", earlier=dict(code="--"), second=dict(code="--.", offset=0))
    ok = dict(kind="inside", left="", right="", inside="--.", evidence="last dot", ok=True)
    assert adjudicate(task, [ok, ok.copy()], ["--."]) == "confirmed"
    assert adjudicate(task, [ok, dict(ok, inside="--")], ["--."]) == "conflict"


def test_disputed_ledger():
    for reader, stamp in LOCK.items():
        assert digest(SPOT / f"{reader}.jsonl") == stamp
    path, count = reviewed_exclusions(SPOT.parent, ["spot", "spot2", "spot3"])
    assert count == 62
    audit = json.loads((SPOT / "audit.json").read_bytes())
    assert audit["counts"] == {
        "gap-confirmed": 57,
        "gap-uncertain": 52,
        "gap-conflict": 1,
        "pulse-confirmed": 1,
    }
    assert len(audit["clips"]) == 111
    excluded = json.loads(path.read_bytes())["clips"][18:]
    ids = {c["id"] for c in audit["clips"] if c["decision"] != "confirmed"}
    assert {c["id"] for c in excluded} == ids
    with pytest.raises(ValueError, match="previous"):
        reviewed_exclusions(SPOT.parent, ["spot", "spot3"])
