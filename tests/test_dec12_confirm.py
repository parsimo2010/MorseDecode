"""The post-rejection reader calibration requires fresh control evidence."""

import pytest

from benchmarks.cw.review.dec12 import confirmed_field, timing_confirm
from benchmarks.cw.review.dec12.resolve import load_json


def test_confirmed_limits_and_control_counts():
    record = load_json(timing_confirm.TEST)
    stats = record["measurements"]["retained"]
    assert stats["total"]["windows"] == 2718
    assert stats["keyed"]["expected"] == 139257
    assert stats["keyed"]["accepted"] == 19283
    assert stats["keyed"]["verified"] == 19268
    assert (stats["weak"]["expected"], stats["weak"]["verified"]) == (79545, 117)
    assert stats["keyed"]["gaps"] == 16495
    assert stats["keyed"]["wrong_gap"] == 20
    assert stats["negative"]["windows"] == 450
    assert not stats["negative"].get("detected")
    report = dict(
        calibration="timing-expanded",
        confirmation=confirmed_field.CONFIRMATION,
        model=record["veto"],
        test=record["previous"],
        limit=0.98,
        gap_limit=0.98,
    )
    confirmed_field.check_report(report)
    for key, value in [
        ("calibration", "timing"),
        ("limit", 0.88),
        ("gap_limit", 0.88),
        ("confirmation", None),
        ("test", "unrelated"),
        ("model", "wrong"),
    ]:
        with pytest.raises(ValueError):
            confirmed_field.check_report(report | {key: value})
