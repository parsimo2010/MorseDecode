import numpy as np
import pytest

from benchmarks.cw.review.dec12 import alternation_context, fast_alternation


def signal(shift, dt, mode):
    sr = 8000
    unit = round(sr * dt)
    cycles = [2, 1, 1, 1, 5, 1, 1, 4, 4, 4, 4]
    limits = unit * np.cumsum([0, *cycles])
    state = np.repeat(np.arange(len(cycles)) % 2 == 0, unit * np.array(cycles))
    repeats = 4
    keyed = np.tile(state, repeats)
    omega = 2 * np.pi / sr
    t = np.arange(len(keyed))
    other = ~keyed if mode == "data" else float(mode == "nearby")
    x = keyed * np.sin(t * omega * 700) + other * np.sin(t * omega * (700 + shift))
    audio = x + np.random.default_rng(95).standard_normal(len(t)) * 0.2
    edges = [[(u / sr, v / sr, ".") for u, v in zip(limits[::2], limits[1::2])]]
    return audio.astype("f"), edges, len(state)


@pytest.mark.parametrize("shift", [-200, 200, 170])
@pytest.mark.parametrize("dt", [0.010, 0.015, 0.03])
def test_fast_alternation(shift, dt):
    x, edges, stop = signal(shift, dt, "data")
    result = fast_alternation.inspect(x[:stop], 700.0, edges)
    assert result and result["trigger"]
    assert abs(result["delta_hz"] - shift) < 20
    check = alternation_context.inspect(x, 700.0, result["delta_hz"], stop, 2 * stop)
    assert max(check.values()) < -0.6


@pytest.mark.parametrize("mode", ["nearby", "silence"])
@pytest.mark.parametrize("dt", [0.010, 0.015, 0.030])
def test_adjacent_cw(mode, dt):
    x, edges, stop = signal(200, dt, mode)
    assert fast_alternation.inspect(x[:stop], 700, edges) is None
    assert fast_alternation.inspect(x[:stop], 700, [edges[0][:2]]) is None
    check = alternation_context.inspect(x, 700, 200, stop, 2 * stop)
    # Leakage at very fast edges can excite the derivative even for a
    # stationary neighbor. The mark/gap test above must reject it.
    assert check["overall"] > -0.25
    assert check["vicinity"] > -0.38


def test_invalid_edges():
    with pytest.raises(ValueError):
        fast_alternation.inspect(np.zeros(1000), 700, [[(0, 0.01, ".")] * 3])
