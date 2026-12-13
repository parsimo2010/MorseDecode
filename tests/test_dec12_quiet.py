"""Guard the distinction between finding a channel and verifying any copy."""

import hashlib
import math
from collections import Counter

import numpy as np
import pytest

from benchmarks.cw.review.dec12 import quiet_features as qr
from benchmarks.cw.review.dec12 import quiet_review as study
from benchmarks.cw.review.dec12.reading_ceiling import breakdown
from benchmarks.cw.review.dec12.survey import save_wave


def keyed(path, freq=705.3, db=0, dit=0.06):
    rate = 8000
    t = np.arange(10 * rate) / rate
    phase = 2 * math.pi * t * freq
    keys = []
    wave = np.zeros(len(t))
    edge = 0.65
    for symbol, pattern in [("K", "-.-"), ("Y", "-.--"), ("N", "-."), ("R", ".-.")]:
        m = []
        for unit in pattern:
            a = edge
            b = a + dit * (3 if unit == "-" else 1)
            wave[(t >= a) & (t < b)] = 1
            m.append([a, b])
            edge = b + dit
        edge += 2 * dit
        keys.append(
            dict(
                symbol=symbol,
                marks=m,
                unit=dit,
                hz=freq,
                pattern=pattern,
                ok=True,
                confidence=0.97,
                space=False,
            )
        )
    assert edge < 10
    noise = np.random.default_rng(14513).normal(0, 1, len(t))
    y = wave * np.cos(phase) * math.sqrt(2 * 2 * 250 / rate) * 10 ** (db / 20) + noise
    y = np.round(y * 30000 / max(abs(y))).astype("<i2").tobytes()
    save_wave(path, y)
    ident = hashlib.sha256(b"8000/2/" + y).hexdigest()
    return dict(id=ident, text="KYNR", chars=keys)


def test_complete_coverage_and_uncertainty(tmp_path):
    name = tmp_path / "s.wav"
    a = keyed(name, db=10)
    b = dict(a, chars=[dict(k) for k in a["chars"]])
    b["chars"][2]["ok"] = False
    result = qr.review(a, b, 10, name)
    assert [g["text"] for g in result["agreed"]] == ["KY"]
    for g in result["agreed"]:
        assert g["readers"] == "yz" and all(w == "yz" for w in g["witnesses"])
    counts = breakdown(a, b, a["chars"], {"proposed": result["agreed"]})
    assert counts["shared_attempt"] == 4 and counts["shared_eligible"] == 3
    assert counts["aligned"] == 3 and counts["proposed"] == 2
    b["chars"] = []
    assert not qr.review(a, b, 10, name)["agreed"]


def test_centered_mark_features(tmp_path):
    path = tmp_path / "check.wav"
    a = keyed(path, db=6)
    data = qr.review(a, a, 10, path)
    assert len(data["agreed"]) == 1 and data["agreed"][0]["text"] == "KYNR"
    info = list(qr.features(data["measurements"][0]))
    assert len(info) == 4 and all(v["modulation_snr"] > 12 for v in info)
    assert all(v["fit_offset"] < 0.4 for v in info)
    assert not any("symbol" in k or "text" in k or "pattern" in k for k in info[0])
    assert all(math.isfinite(v) for x in info for v in x.values())
    assert all(x.keys() == info[0].keys() for x in info)
    assert info[-1]["after_change_min"] == 0
    truth = [dict(k, word_before=False) for k in a["chars"]]
    k0 = study.labels(data["agreed"][0], data["measurements"][0], truth)
    assert len(k0[0]) == 4 and all(x["ok"] for x in k0[0] + k0[1])
    assert len(k0[1]) == 3
    selected = study.select_groups(study.LOW, data, [([1] * 4, [1] * 4)], (0.98, 0.98))
    assert len(selected) == 1 and selected[0]["witnesses"] == ["yz"] * 4
    assert not study.select_groups(study.LOW, data, [([0] * 4, [1] * 4)], (0.98, 0.98))
    path.write_bytes(path.read_bytes()[:-2] + bytes([0, 1]))
    with pytest.raises(ValueError, match="modified"):
        qr.review(a, a, 10, path)


def test_uncertain_gap_forces_split(tmp_path):
    path = tmp_path / "sample.wav"
    a = keyed(path, db=14)
    b = dict(a, chars=[dict(k) for k in a["chars"]])
    b["chars"][1]["space"] = True
    result = qr.review(a, b, 10, path)
    assert [g["text"] for g in result["agreed"]] == ["KY", "NR"]


def test_registration_before_scoring():
    assert len(study.POINTS) == 8
    assert (
        study.LOW.packs[study.LOW.final][0] + study.LOW.packs[study.LOW.final][1]
        <= study.LOW.packs[study.LOW.train][0]
    )
    a = study.minimum(
        {
            "keyed": dict(accepted=1000, verified=999, gaps=800, wrong_gap=2),
            "weak": dict(accepted=100, verified=99),
        }
    )
    b = study.minimum(a)
    b["keyed"]["verified"] = 997
    assert study.eligible(a, True) and study.eligible(a)
    assert study.eligible(b) and not study.eligible(b, True)
    assert study.choose(study.LOW, [b, a, a]) == 1
    b["weak"]["verified"] = 98
    assert not study.eligible(b)
    b["weak"]["verified"] = 100
    b["negative"]["detected"] = 1
    assert not study.eligible(b)
    b["negative"] = Counter()
    b["keyed"]["unread_between"] = 1
    assert not study.eligible(b)
    assert study.choose(study.LOW, [b]) is None


def test_independent_pairs(tmp_path):
    a = keyed(tmp_path / "one.wav", db=17)
    calls = []
    for cfg in [study.LOW, study.HAND]:
        data = qr.review(a, a, 10, tmp_path / "one.wav", cfg.pair)
        scores = [([1] * 4, [1] * 4)]
        selected = study.select_groups(cfg, data, scores, (0.99, 0.99))
        assert selected[0]["witnesses"] == [cfg.pair] * 4
        other = study.HAND if cfg == study.LOW else study.LOW
        with pytest.raises(ValueError, match="Incorrect pair"):
            study.select_groups(other, data, scores, (0.99, 0.99))
        calls.append(selected[0]["text"])
    assert calls == ["KYNR", "KYNR"]
    assert study.HAND.start + 6 * study.N <= study.HAND.test
    assert study.LOW.start + 6 * study.N <= study.HAND.start


def test_hand_and_weak_priorities():
    base = study.minimum({"keyed": dict(accepted=100, verified=100, gaps=96)})
    a, b = study.minimum(base), study.minimum(base)
    a["timing:erratic"]["verified"] = 90
    b["very-weak"]["verified"] = 80
    assert study.choose(study.HAND, [b, a]) == 1
    assert study.choose(study.LOW, [b, a]) == 0


def test_followup_interruptions():
    from benchmarks.cw.review.dec12.quiet_retest import truncate

    keys = [
        dict(unit=0.06, marks=[[t, t + 0.06]], space=s)
        for t, s in [(0.0, False), (0.24, True), (0.49, False), (0.99, False)]
    ]
    scores = [0.99] * 4
    assert truncate(keys, scores) == [0.99, 0.0, 0.0, 0.99]
    assert scores == [0.99] * 4


def test_low_power_support_and_independent_witness(tmp_path):
    from copy import deepcopy

    from benchmarks.cw.review.dec12 import integrated_review as ir

    path = tmp_path / "pulse.wav"
    a = keyed(path, db=-5, dit=0.15)
    b = deepcopy(a)
    row = ir.review(a, b, 10, path)
    assert len(row["agreed"]) == 1
    assert row["agreed"][0]["readers"] == "mn"
    assert row["agreed"][0]["text"] == "KYNR"
    assert all(np.isfinite(x["support_focus_min"]) for x in row["measurements"][0])
    b["chars"][2]["ok"] = False
    split = ir.review(a, b, 10, path)
    assert [k["symbol"] for r in split["agreed"] for k in r["keys"]] == ["K", "Y"]


def test_low_power_comparison_is_separate():
    from benchmarks.cw.review.dec12 import integrated_review as ir
    from benchmarks.cw.review.dec12 import quiet_field as judge

    assert len(ir.POINTS) == len(study.POINTS) + 4
    assert judge.methods(study.HAND) == study.methods(study.HAND)
    assert judge.methods(study.LOW) == study.methods(study.LOW)
    assert judge.methods(ir.STUDY) == ir.methods()
    assert judge.verified(study.LOW)[1]
    for setting in (study.HAND, study.LOW, ir.STUDY):
        assert setting.start + 6 * study.N <= setting.test or setting.test + 2 * study.N <= setting.start
