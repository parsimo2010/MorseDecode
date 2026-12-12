import hashlib
import wave

import numpy as np
import pytest

from benchmarks.cw.review.dec12 import rediscovery as rd


def test_overlapping_observations_do_not_fill_a_gap():
    assert rd.coverage(0, 100, [(-5, 40), (1, 32), (26, 51), (52, 130)]) == 0.99
    with pytest.raises(ValueError):
        rd.coverage(8, 8, [])


def test_coverage_follows_search_stages_at_both_bandwidths():
    ref = dict(first=0, last=100, hz=-43)
    values = rd.assess(
        ref,
        [
            (0, 50, -33, "primary"),
            (31, 101, -25, "primary"),
            (50, 100, -54, "deep"),
            (45, 101, -44, "transient"),
        ],
    )
    assert values["primary_10hz_any"] == 1
    assert values["primary_10hz_full"] == 0
    assert values["deep_10hz_full"] == 0
    assert values["transient_10hz_full"] == 1
    assert values["primary_18hz_full"] == 1
    assert rd.assess(dict(hz=None), []) == dict(no_reference_pitch=1)


def test_unresolved_pitch_uses_only_verified_audio(tmp_path):
    rate = 8000
    t = np.arange(rate * 3) / rate
    raw = (15000 * np.cos(2 * np.pi * 743 * t) * ((t % 0.3) < 0.14)).astype("<i2").tobytes()
    (tmp_path / "audio").mkdir()
    with wave.open(str(tmp_path / "audio" / "blind.wav"), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", "NONE"))
        f.writeframes(raw)
    clip = dict(
        id="blind", pcm_sha256=hashlib.sha256(raw).hexdigest(), start_frame=400, end_frame=len(t) + 400
    )
    rec = dict(sample_rate=rate)
    assert abs(rd.estimate_pitch(tmp_path, rec, clip) - 743) <= 1
    clip["pcm_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        rd.estimate_pitch(tmp_path, rec, clip)
