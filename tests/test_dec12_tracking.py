import numpy as np
import pytest

from benchmarks.cw.review.dec12.carrier_tracking import SR, restore, retune


@pytest.mark.parametrize("side", ["r", "s"])
@pytest.mark.parametrize(("off", "slope"), [(4, 0.1), (-6, -0.08)])
def test_independent_linear_tracking(side, off, slope):
    t = np.arange(40 * SR) / SR - 20
    freq = 700 + off + t * slope
    phase = 2 * np.pi * (700 + off + t * slope / 2) * t
    y = np.sin(phase) * 1800 * (np.cos(2 * np.pi * 1.75 * t) > -0.3)
    x = y + np.random.default_rng(323).normal(0, 2250, len(t))
    data, estimates, stamps = retune(np.rint(x).astype("<i2").tobytes(), side)
    assert len(data) == 2 * len(x)
    assert abs(np.interp(np.arange(len(t)), stamps, estimates) + 700 - freq).mean() < 0.21
    row = dict(chars=[dict(marks=[[12, 12.05]], hz=700)])
    restored = restore(row, estimates, stamps)
    assert restored["chars"][0]["marks"] == [[12, 12.05]]
    assert abs(restored["chars"][0]["hz"] - freq[12 * SR]) < 0.21
    z = np.frombuffer(data, "<i2")
    # Measure frequency after correction without using the tracking path.
    for i in (4, 12, 28):
        powers = abs(np.fft.rfft(z[i * SR : (i + 4) * SR]))
        assert abs(powers.argmax() / 4 - 700) <= 0.25


@pytest.mark.parametrize("side", ["r", "s"])
@pytest.mark.parametrize("samples", [499, 320000])
def test_blind_silence(side, samples):
    original = bytes(samples * 2)
    x, shifts, positions = retune(original, side)
    assert x == original
    assert np.all(shifts == 0)
    assert np.all(np.diff(positions) > 0)
    assert not restore(dict(chars=[]), shifts, positions)["chars"]
