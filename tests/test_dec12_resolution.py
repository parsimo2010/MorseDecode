"""Check overlap handling, source clocks, word-aware splitting and review edges."""

from copy import deepcopy

import numpy as np

from benchmarks.cw.review.dec12.interference import assess
from benchmarks.cw.review.dec12.resolve import (
    Timeline,
    ambiguous_boundaries,
    crop,
    fragments,
    history,
    split_gaps,
    stamps,
)


def points():
    return [
        dict(t0=i + 0.1, t1=i + 0.66, hz=4822.36, pattern=pattern, id="a", index=i)
        for i, pattern in enumerate(["--.-", "-.-.", "-...-", "-..-", ".-.-."])
    ]


def test_strong_interference_separate_from_target():
    t = np.arange(16000) / 8000
    target = np.sin(2 * np.pi * 700 * t)
    near = np.sin(2 * np.pi * 590 * t)
    clean = assess(target, 700, 450)
    mixed = assess(target + 2 * near, 700, 450)
    assert clean["status"] == "below-threshold"
    assert mixed["status"] == "peak" and abs(mixed["offset_hz"] + 110) < 1.5
    assert 4.4 < mixed["db_relative"] < 7.5
    assert assess(target[:400], 700, 450)["status"] == "short"


def test_literal_copy_abstains_at_unknown_spacing():
    def sender(gaps):
        start = 0.3
        keys = []
        for gap in [*gaps, 0]:
            keys.append(dict(marks=[[start, start + 0.05]], unit=0.05, space=gap >= 5, gap="joint"))
            start += 0.05 * (1 + gap)
        return keys

    gaps = dict(ambiguous_boundaries(sender([3, 7, 3, 5, 3])))
    assert list(gaps) == [3]
    assert list(split_gaps(list(range(6)), gaps)) == [[0, 1, 2, 3], [4, 5]]
    assert not dict(ambiguous_boundaries(sender([3, 5.1, 3, 5, 3])))
    assert not dict(ambiguous_boundaries(sender([3, 7, 3, 7, 3])))


def test_only_same_keys_and_origin_are_duplicates():
    data = points()
    table = Timeline(data)
    again = [dict(r, hz=r["hz"] + 6, t0=r["t0"] + 0.008, id="b") for r in data]
    assert [x[0] for x in table.exclusions(again).values()] == ["repeat"] * 5
    assert not table.exclusions([dict(r, hz=r["hz"] + 34, t0=r["t0"] + 0.04) for r in again])
    alternate = deepcopy(again)
    alternate[2]["pattern"] = "..."
    assert table.exclusions(alternate)[2][0] == "contested-overlap"
    mirror = [dict(r, hz=-r["hz"]) for r in again]
    assert all(x[0] == "simultaneous-image" for x in table.exclusions(mirror).values())
    assert len(table.exclusions(mirror)) == 5
    assert not table.exclusions(mirror[:1])
    assert not Timeline([]).exclusions(data)


def test_old_intervals_only_suppress_actual_time_and_frequency_overlaps():
    data = points()
    prior = dict(t0=1.82, t1=3.14, hz=4820, pattern=None, id="before")
    known = Timeline([prior])
    assert list(known.exclusions(data)) == [2, 3]
    assert not known.exclusions([dict(r, hz=4780) for r in data])
    assert not known.exclusions([dict(r, t0=r["t0"] + 10, t1=r["t1"] + 10) for r in data])


def test_split_on_words_and_keep_marks_on_input_clock():
    keys = [
        dict(marks=[[i + 0.2, i + 0.45]], pattern="-", hz=697.25, unit=0.083, space=(i % 5 == 4))
        for i in range(30)
    ]
    blocks = list(fragments(keys, range(30), 12))
    assert list(map(len, blocks)) == [10, 10, 10]
    bounds = [crop(keys, part, 30 * 8000) for part in blocks]
    assert all(a[1] < b[0] for a, b in zip(bounds, bounds[1:]))
    assert bounds[0][0] < 0.2 * 8000 and bounds[-1][1] > 29.45 * 8000
    trial = dict(channel=dict(first=144000, tuning=-1639.5), group=dict(keys=keys), ref="x")
    physical = stamps(trial)
    assert physical[0]["t0"] == 3.2 and physical[-1]["t1"] == 32.45
    assert physical[-1]["hz"] == -1642.25


def test_inexact_old_catalog_is_rejected(tmp_path):
    import pytest

    changed = tmp_path / "old.json"
    changed.write_text('{"version":1,"recordings":[]}')
    with pytest.raises(ValueError, match="pinned"):
        history(changed)


def test_historic_transmitter_may_be_tuned_off_center(tmp_path, monkeypatch):
    import json

    from benchmarks.cw.review.dec12 import resolve

    path = tmp_path / "previous.json"
    c = dict(start_frame=8000, end_frame=24000, id="older", measurements=dict(tone_hz=672.45))
    r = dict(
        sha256="recording",
        sample_rate=8000,
        channel=dict(capture_sha256="capture", offset_hz=-3800, tone_hz=700),
        clips=[c],
    )
    path.write_text(json.dumps(dict(recordings=[r])))
    monkeypatch.setattr(resolve, "PINNED", resolve.digest(path))
    records = resolve.history(path)["capture"]
    assert records[0]["hz"] == -3827.55
    t = resolve.Timeline(records)
    assert t.exclusions([dict(t0=1.4, t1=1.8, hz=-3825, pattern=".-")])[0][0] == "prior-interval"
    assert t.exclusions([dict(t0=1.4, t1=1.8, hz=-3800, pattern=".-")]) == {}
