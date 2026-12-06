"""Check acoustic estimates against a keyed signal with known noise power and spacing."""

import numpy as np
import pytest

from benchmarks.cw.measure import measure, patterns


@pytest.mark.parametrize("stretch", [1.0, 2.0])
def test_spacing_speed_and_snr(stretch):
    rng = np.random.default_rng(3111)
    rate, unit, tone = 8000, 480, 703
    text = "PARIS PARIS PARIS"
    codes, words = patterns(text)
    envelope = [np.zeros(unit)]
    for i, code in enumerate(codes):
        if i:
            envelope.append(np.zeros(round((7 if i in words else 3) * unit * stretch)))
        for j, mark in enumerate(code):
            if j:
                envelope.append(np.zeros(unit))
            envelope.append(np.ones(unit if mark == "." else 3 * unit))
    envelope.append(np.zeros(unit))
    key = np.concatenate(envelope)
    # A unit sinusoid has 0.5 mean power. Real white noise contributes
    # 250/(rate/2) of its power in the positive-frequency analysis passband.
    variance = 0.5 / (10**1.6 * 250 / (rate / 2))
    audio = key * np.sin(2 * np.pi * tone * np.arange(len(key)) / rate) + rng.normal(
        0, variance**0.5, len(key)
    )
    metrics = measure(audio, rate, text, {}, tone)
    assert metrics["measured_marks"] == metrics["expected_marks"]
    assert metrics["character_wpm"] == pytest.approx(20, abs=0.7)
    assert metrics["farnsworth_ratio"] == pytest.approx(stretch, abs=0.07)
    assert metrics["effective_wpm"] == pytest.approx(1000 / (31 + 19 * stretch), abs=0.5)
    assert metrics["element_jitter_pct"] < 9
    assert metrics["snr_250hz_db"] == pytest.approx(16, abs=2)
    single = measure(audio[: unit * 13], rate, "P", {}, tone)
    assert "farnsworth_ratio" not in single
