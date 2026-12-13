"""Test the joint acoustic matching on unambiguous and interrupted keys."""

import hashlib
from copy import deepcopy

import numpy as np
import pytest

from benchmarks.cw.review.dec12.joint_features import READERS, assess, context
from benchmarks.cw.review.dec12.survey import save_wave


def signal(tmp_path):
    chars = []
    y = np.zeros(16000)
    t = 0.25
    for ch, pattern in [("A", ".-"), ("N", "-."), ("U", "..-")]:
        marks = []
        for elem in pattern:
            stop = t + (0.15 if elem == "-" else 0.05)
            marks.append([t, stop])
            y[round(8000 * t) : round(8000 * stop)] = 1
            t = stop + 0.05
        t += 0.1
        chars.append(
            dict(
                symbol=ch,
                pattern=pattern,
                marks=marks,
                unit=0.05,
                hz=701,
                ok=True,
                space=False,
                confidence=0.95,
            )
        )
    y *= 17000 * np.sin(2 * np.pi * 701 * np.arange(len(y)) / 8000)
    pcm = np.rint(y + np.random.default_rng(523).normal(0, 400, len(y))).astype("<i2").tobytes()
    ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
    path = tmp_path / (ident + ".wav")
    save_wave(path, pcm)
    passes = [dict(id=ident, text="ANU", chars=deepcopy(chars)) for _ in READERS]
    return path, 2, passes


def test_multi_reader(tmp_path):
    path, duration, passes = signal(tmp_path)
    result = assess((path, duration, passes))
    assert len(result["agreed"]) == 1
    assert result["agreed"][0]["text"] == "ANU"
    assert all(len(w) == 10 for w in result["agreed"][0]["witnesses"])
    for row in context(result["measurements"][0]):
        assert row["credible"] == 10
        assert all(np.isfinite(x) for x in row.values())
        assert not {"pattern", "text", "id", "symbol", "keys"}.intersection(row)


@pytest.mark.parametrize("reason", ["uncertain", "too-few", "different", "missing", "word"])
def test_no_unwitnessed_joins(tmp_path, reason):
    path, duration, passes = signal(tmp_path)
    if reason == "uncertain":
        for row in passes[1:]:
            row["chars"][1]["ok"] = False
    elif reason == "too-few":
        for row in passes[2:]:
            row["chars"] = []
    elif reason == "different":
        passes[-1]["chars"][1].update(symbol="A", pattern=".-")
    elif reason == "word":
        passes[-1]["chars"][1]["space"] = True
    else:
        for row in passes:
            row["chars"].pop(1)
    assert assess((path, duration, passes))["agreed"] == []


def test_changed_identity(tmp_path):
    path, duration, passes = signal(tmp_path)
    passes[0]["id"] = "wrong"
    with pytest.raises(ValueError):
        assess((path, duration, passes))


def test_splits_without_supplying_unobserved_keys(tmp_path):
    from benchmarks.cw.review.dec12.joint_review import screen

    row = assess(signal(tmp_path))
    group = row["agreed"][0]
    confident = [1.0, 1.0, 1.0]
    assert len(list(screen(group, (confident, confident), (3, 0.995, 0.99)))) == 1
    assert not list(screen(group, ([1, 0.7, 1], confident), (3, 0.995, 0.99)))
    assert not list(screen(group, (confident, [0, 0, 0]), (3, 0.995, 0.99)))


def test_complete_coverage_and_precision_are_required():
    from benchmarks.cw.review.dec12.joint_review import N, acceptable

    data = dict(
        total=dict(windows=5 * N),
        negative=dict(windows=1125),
        keyed=dict(accepted=12000, verified=11990, gaps=7812),
        weak=dict(accepted=120, verified=119),
    )
    assert acceptable(data, False)
    for group, key, value in [
        ("keyed", "unread_between", 1),
        ("negative", "detected", 1),
        ("weak", "verified", 118),
        ("keyed", "wrong_gap", 41),
        ("total", "windows", 5 * N - 1),
    ]:
        x = deepcopy(data)
        x[group][key] = value
        assert not acceptable(x, False)


def test_joint_literal_witnesses(tmp_path):
    from benchmarks.cw.review.dec12.joint_field import supported

    path, duration, copies = signal(tmp_path)
    for i, r in enumerate(copies):
        r["chars"][i % 3]["ok"] = False
    group = assess((path, duration, copies))["agreed"][0]
    assert supported(group)
    assert len(set(k["pair"] for k in group["keys"])) > 1
    for slot, value in (("pair", "tt"), ("certain", "g"), ("b", 999)):
        invalid = deepcopy(group)
        invalid["keys"][0][slot] = value
        assert not supported(invalid)
    group["witnesses"].pop()
    assert not supported(group)


def test_joint_rejects_missing_and_mixed_reads(tmp_path):
    import gzip
    import json

    from benchmarks.cw.review.dec12.joint_field import observations

    def example(path, ids):
        with gzip.open(path, "wb") as f:
            for ident in ids:
                f.write(json.dumps(dict(id=ident)).encode() + b"\n")
        return path

    a = example(tmp_path / "left", "abc")
    durations = dict(a=10, b=None, c=12)
    rows = list(observations([a, a], durations, tmp_path))
    assert [(p.name, d) for p, d, _ in rows] == [("a.wav", 10), ("c.wav", 12)]
    for wrong in ("ac", "ab", "abcd", "bac", "aac"):
        b = example(tmp_path / "right", wrong)
        with pytest.raises(ValueError):
            list(observations([a, b], durations, tmp_path))
