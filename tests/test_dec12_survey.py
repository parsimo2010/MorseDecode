"""Full-band detection, native-clock demodulation and isolation of December recordings."""

import hashlib
import struct

import numpy as np
import pytest

from benchmarks.cw.review.dec12 import deep, survey


def test_zero_length_header_uses_the_integer_iq_payload_without_changing_the_file(tmp_path):
    h = bytearray(216)
    struct.pack_into(
        "<4sI8sIHHIIHH4sI", h, 0, b"RIFF", 0, b"WAVEfmt ", 16, 1, 2, 48_000, 192_000, 4, 16, b"auxi", 164
    )
    for offset in (44, 60):
        struct.pack_into("<8H", h, offset, 2026, 12, 1, 9, 20, 18, 0, 0)
    struct.pack_into("<I", h, 76, 7045000)
    struct.pack_into("<4sI", h, 208, b"data", 0)
    data = bytes(h) + np.tile(np.array([16384, -8192], dtype="<i2"), 1200).tobytes()
    path = tmp_path / "unfinished.wav"
    path.write_bytes(data)
    src = survey.inspect(path)
    assert src["zero_length_recovered"] and src["frames"] == 1200
    assert src["center_hz"] == 7045000
    assert src["sha256"] == hashlib.sha256(data).hexdigest()
    x = survey.block(tmp_path, src, 200, 600)
    assert np.all(x == 0.5 - 0.25j)
    assert path.read_bytes() == data
    invalid = tmp_path / "partial.wav"
    invalid.write_bytes(data + b"x")
    with pytest.raises(ValueError):
        survey.inspect(invalid)


def test_context_never_crosses_partition_boundary():
    f = survey.RATE
    spans = [[0, 90 * f, "train"], [90 * f, 150 * f, "guard"], [150 * f, 181 * f, "valid"]]
    jobs = list(survey.jobs(None, None, [{"partition": spans}]))
    assert jobs[0][4] == 0
    for a, b in zip(jobs, jobs[1:]):
        assert a[5] == b[4]
    assert jobs[-1][5] == 181 * f
    for _, _, _, split, left, right, start, stop in jobs:
        lo, hi, _ = next(s for s in spans if s[2] == split)
        assert lo <= start <= left < right <= stop <= hi


@pytest.mark.parametrize("freq,unit", [(-22380, 0.018), (3, 0.06), (23017, 0.24)])
def test_signed_offset_and_extreme_speeds(freq, unit):
    t = np.arange(8 * 48000) / 48000
    envelope = (t % (8 * unit) < unit) | ((t % (8 * unit) >= 2 * unit) & (t % (8 * unit) < 5 * unit))
    x = (np.exp(2j * np.pi * freq * t) * envelope).astype("F")
    rng = np.random.default_rng(2)
    x += 0.01 * (rng.normal(size=len(t)) + 1j * rng.normal(size=len(t)))
    spectrum, n = survey.fft_block(x)
    assert min(abs(f - freq) for f, _, _ in survey.peaks(x)) <= 9
    assert min(abs(k / n - freq) for k, _, _ in deep.weak_peaks(x, spectrum, n)) <= 1
    k = survey.locate(spectrum, n, freq)
    assert abs(k / n - freq) < 0.5
    pcm, _ = survey.render(spectrum, n, k, len(x) // 6)
    y = np.frombuffer(pcm, dtype="<i2")
    assert len(y) == len(x) // 6
    assert np.argmax(abs(np.fft.rfft(y))) / 8 == pytest.approx(700, abs=0.5)
    block = survey.baseband(spectrum, n, k, 500)[:4000]
    assert survey.plausible(survey.morphology(block))
    # A literal comparison of the key state on the source and audio timeline.
    mixed = y * np.exp(-2j * np.pi * 700 * t[::6])
    recovered = abs(np.convolve(mixed, np.ones(40) / 40, "same"))
    assert np.mean((recovered > 0.5 * np.max(recovered)) == envelope[::6]) > 0.977


def test_steady_carrier_is_not_sufficient_keying_evidence():
    assert not survey.plausible(survey.morphology(np.ones(5000, dtype="F")))
