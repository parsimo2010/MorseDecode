import copy
import hashlib
import math

import numpy as np
import pytest

from benchmarks.cw.review.dec12.survey import save_wave
from benchmarks.cw.review.dec12.timing_review import (
    GAP,
    LIMIT,
    keep,
    references,
    retained,
    review,
    tempo,
)


def sample(tmp_path):
    env = np.zeros(80000)
    chars = []
    for i in range(8):
        start = 1 + i * 0.8
        marks = [[start, start + 0.075], [start + 0.15, start + 0.375]]
        for a, b in marks:
            env[round(a * 8000) : round(b * 8000)] = 1
        chars.append(
            dict(
                symbol="A",
                pattern=".-",
                marks=marks,
                ok=True,
                confidence=0.995,
                unit=0.075,
                hz=700,
                space=True,
            )
        )
    t = np.arange(len(env)) / 8000
    data = np.rint(18000 * env * np.cos(2 * np.pi * t * 700)).astype("<i2").tobytes()
    ident = hashlib.sha256(b"8000/2/" + data).hexdigest()
    path = tmp_path / (ident + ".wav")
    save_wave(path, data)
    row = dict(id=ident, chars=chars, text="A A A A A A A A")
    return path, row


def test_uneven_clock_evidence_and_gap_veto(tmp_path):
    path, a = sample(tmp_path)
    b = copy.deepcopy(a)
    b["chars"][2]["marks"][1][1] += 0.007
    result = review(a, b, 10, path)
    assert len(result["agreed"]) == 1
    group = result["agreed"][0]
    values = result["measurements"][0]
    keys = group["keys"]
    assert len(keys) == 8
    assert group["readers"] == "op" and all(math.isfinite(v) for v in values[2].values())
    yes = [1.0] * 8
    spaces = yes.copy()
    spaces[3] = GAP - 0.0001
    assert [len(k["keys"]) for k in keep(group, yes, spaces)] == [4, 4]
    marks = yes.copy()
    marks[2] = LIMIT - 0.0001
    assert [len(k["keys"]) for k in keep(group, marks, yes)] == [5]
    with pytest.raises(ValueError, match="Missing"):
        list(keep(group, yes[:2], yes))
    assert tempo(keys, 2)["local_dash"] == pytest.approx(3)
    # A deliberately mislabeled space and a shifted pulse in a known simulation.
    expected = [dict(k, word_before=i != 3) for i, k in enumerate(a["chars"])]
    witnesses, gaps = references(group, values, expected)
    assert len(witnesses) == 8 and all(k["ok"] for k in witnesses)
    assert [i for i, g in enumerate(gaps) if not g["ok"]] == [2]
    moved = copy.deepcopy(expected)
    moved[4]["marks"][0][1] += 0.05
    witnesses, gaps = references(group, values, moved)
    assert [i for i, k in enumerate(witnesses) if not k["ok"]] == [4]
    assert [i for i, g in enumerate(gaps) if not g["ok"]] == [2, 3, 4]


def test_two_valid_copies_required(tmp_path):
    path, a = sample(tmp_path)
    b = copy.deepcopy(a)
    for k in b["chars"]:
        k["ok"] = False
    result = review(a, b, 10, path)
    assert not retained(result, ())["agreed"]
    assert result["reasons"]["b-uncertain"] == 8
    with pytest.raises(ValueError, match="Different blind"):
        review(a, dict(b, id="other"), 10, path)
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(ValueError, match="modified"):
        review(a, a, 10, path)


def test_cannot_fill_disagreement(tmp_path):
    path, a = sample(tmp_path)
    b = copy.deepcopy(a)
    b["chars"][3]["pattern"] = "-."
    b["chars"][3]["symbol"] = "N"
    result = review(a, b, 10, path)
    assert [len(group["keys"]) for group in result["agreed"]] == [3, 4]
    assert all(k["a"] != 3 and k["b"] != 3 for g in result["agreed"] for k in g["keys"])
    assert result["reasons"]["different-key"] == 1
