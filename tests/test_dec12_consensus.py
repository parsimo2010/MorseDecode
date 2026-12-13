"""Time-aligned review invariants. No catalog answers or production decoder."""

import hashlib
from copy import deepcopy

import numpy as np
import pytest

from benchmarks.cw.measure import CODES
from benchmarks.cw.review.dec12.consensus import (
    decision,
    divide,
    examine,
    matching,
    text,
)
from benchmarks.cw.review.dec12.survey import save_wave


def paired(tmp_path, literal="Q7 X?", unit=0.051, carrier=700, steady=False):
    marks = []
    t = 0.2
    for s in literal:
        if s == " ":
            marks[-1]["space"] = True
            t += 4 * unit
            continue
        keyed = []
        for m in CODES[s]:
            end = t + (1 if m == "." else 3) * unit
            keyed.append([t, end])
            t = end + unit
        marks.append(
            dict(pattern=CODES[s], symbol=s, marks=keyed, hz=700, unit=unit, ok=True, space=False)
        )
        t += 2 * unit
    time = np.arange(round(8000 * (t + 0.2))) / 8000
    gate = np.full_like(time, float(steady))
    for c in marks:
        for i, j in c["marks"]:
            gate[round(8000 * i) : round(8000 * j)] = 1
    noise = np.random.default_rng(3).normal(0, 0.009, len(time))
    x = gate * 0.5 * np.cos(2 * np.pi * carrier * time) + noise
    pcm = np.rint(x * 32767).astype("<i2").tobytes()
    ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
    a = dict(id=ident, chars=marks)
    b = deepcopy(a)
    for c in b["chars"]:
        c["marks"] = [[i + 0.001, j - 0.001] for i, j in c["marks"]]
    path = tmp_path / "anonymous.wav"
    save_wave(path, pcm)
    return a, b, len(x) / 8000, path


@pytest.mark.parametrize("unit", [0.018, 0.055, 0.24])
def test_literal_marks_and_timing_are_verified(tmp_path, unit):
    result = examine(*paired(tmp_path, unit=unit))
    assert result["paired"] == 4
    assert len(result["agreed"]) == 1
    assert result["agreed"][0]["text"] == "Q7 X?"
    assert result["agreed"][0]["keys"][0]["delta"] == 0.001


def test_witness_may_not_be_inferred_from_a_shared_string(tmp_path):
    a, b, duration, path = paired(tmp_path)
    b["chars"][1]["marks"][0][1] += 0.04
    b["chars"][2]["ok"] = False
    b["chars"][-1]["hz"] = 735
    result = examine(a, b, duration, path)
    assert result["paired"] == 1
    assert result["agreed"] == []
    assert result["reasons"]["different-edges"] == 1
    assert result["reasons"]["b-off-target"] == 1


def test_loud_steady_and_wrong_carrier_do_not_corroborate_copy(tmp_path):
    assert not examine(*paired(tmp_path, steady=True))["agreed"]
    assert not examine(*paired(tmp_path, carrier=813))["agreed"]


def test_uncertain_gap_is_not_forced_and_omissions_break_the_run(tmp_path):
    a, b, duration, _ = paired(tmp_path, literal="CQ DUT")
    b["chars"][1]["space"] = False
    matches, _, _ = matching(a, b, duration)
    groups = divide(matches)
    assert text(groups[0]) == "CQ DUT"
    assert groups[0][1]["gap"] == "measured-word"
    # 4.6 dits, without strong sender-specific corroboration.
    for r in matches[2:]:
        r["marks"] = [[a - 0.051 * 2.4, b - 0.051 * 2.4] for a, b in r["marks"]]
    assert [text(g) for g in divide(matches)] == ["CQ", "DUT"]
    b["chars"].pop(2)
    assert [text(g) for g in divide(matching(a, b, duration)[0])] == ["CQ", "UT"]


def test_edge_evidence_requires_real_audio(tmp_path):
    a, b, duration, path = paired(tmp_path)
    a["id"] = b["id"] = "different"
    with pytest.raises(ValueError, match="modified"):
        examine(a, b, duration, path)


def test_reject_single_mark_clock_inference():
    assert decision([{}], None) == "insufficient-pulses"


@pytest.mark.parametrize("unit", [0.016, 0.067, 0.24])
def test_integrating_complex_marks_and_annotating_gaps(tmp_path, unit):
    from benchmarks.cw.review.dec12.faint_review import keep, review

    a, b, duration, path = paired(tmp_path, literal="Q7 R3 67", unit=unit)
    a["text"] = b["text"] = "Q7 R3 67"
    result = review(a, b, duration, path)
    assert len(result["agreed"]) == 1
    group = result["agreed"][0]
    assert group["text"] == "Q7 R3 67"
    assert len(result["measurements"][0]) == 6
    for row in result["measurements"][0]:
        assert row["integrated_mid"] > 8 and row["consistency"] > 0.75
    assert [g["text"] for g in keep(group, [1, 1, 1, 0, 1, 1])] == ["Q7 R", "67"]
    with pytest.raises(ValueError, match="Incomplete"):
        list(keep(group, [1] * 2))
    group["keys"][1]["votes"] = 1
    assert [g["text"] for g in keep(group, [1] * 6)] == ["Q7", "R3 67"]
    b["id"] = "changed"
    with pytest.raises(ValueError, match="Different"):
        review(a, b, duration, path)


def test_independent_integrators_reject_unkeyed(tmp_path):
    from benchmarks.cw.review.dec12.faint_review import review

    a, b, duration, path = paired(tmp_path, steady=True)
    a["text"] = b["text"] = "Q7 X?"
    assert not review(a, b, duration, path)["agreed"]
