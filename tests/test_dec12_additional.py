"""Waveform transforms and publication archives must not change key clocks or audit paths."""

from hashlib import sha256

import numpy as np
import pytest

from benchmarks.cw.review.dec12.coherent import enhance
from benchmarks.cw.review.dec12.evidence_package import write_part
from benchmarks.cw.review.dec12.survey import digest, save_wave
from benchmarks.cw.review.dec12.verify_pcm import check


@pytest.mark.parametrize("variant", ["smooth", "real"])
def test_blind_weak_view_preserves_times(variant, tmp_path):
    rng = np.random.default_rng(596)
    t = np.arange(8000 * 8) / 8000
    gate = t % 1 < 0.40
    x = (
        0.2 * gate * np.cos(2 * np.pi * (699.2 * t + 0.06 * t * t)) + rng.normal(0, 0.25, len(t))
    ).astype("f")
    pcm, info = enhance(x, variant)
    y = np.frombuffer(pcm, dtype="<i2").astype("f")
    assert len(y) == len(t)
    assert 0 < info["peak"] and -0.8 <= info["frequency"][1] <= 0.5
    assert np.mean(y[gate] ** 2) > np.mean(y[~gate] ** 2) * 8
    key = sha256(b"8000/2/" + pcm).hexdigest()
    path = tmp_path / "wave.wav"
    save_wave(path, pcm)
    assert check(path, key, len(y)) == len(y)
    with pytest.raises(ValueError, match="Changed"):
        check(path, "wrong", len(y))


def test_release_member_verification(tmp_path):
    sample = tmp_path / "file.txt"
    sample.write_bytes(b"sample")
    path = tmp_path / "trial.zip"
    meta = write_part(path, {"first": sample})
    assert meta["members"] == {"first": digest(sample)}
    assert meta["sha256"] == digest(path)
    sample.write_bytes(b"new")
    with pytest.raises(ValueError, match="Incorrect evidence checksum"):
        write_part(path, {"first": sample})
