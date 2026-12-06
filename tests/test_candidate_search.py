from scipy import ndimage
from scipy.io import wavfile
import numpy as np
import pytest

from benchmarks.cw.find_candidates import catalog_intervals, class_jitter, open_capture, scan
from benchmarks.cw.measure import CODES


@pytest.mark.parametrize("wpm,snr,jitter", [(10, 25, 0), (17, 0, 0.18), (60, 20, 0)])
def test_find_rare_keying_without_labels(tmp_path, wpm, snr, jitter):
    rate = 8000
    rng = np.random.default_rng(1303)
    segments = []

    def key(level, units):
        scale = rng.uniform(1 - jitter, 1 + jitter) if jitter else 1
        segments.append(np.full(round(rate * 1.2 / wpm * units * scale), level))

    for word in "CQ DE K3TEST CQ".split():
        for char in word:
            for mark in CODES[char]:
                key(1.0, 1 if mark == "." else 3)
                key(0.0, 1)
            key(0.0, 2)
        key(0.0, 4)
    envelope = ndimage.gaussian_filter1d(np.concatenate(segments), 12)
    t = np.arange(len(envelope)) / rate
    # White noise has bandwidth rate/2. Key-down unit sine power is 1/2.
    noise_sd = np.sqrt(0.5 * (rate / 2) / 250) * 10 ** (-snr / 20)
    signal = envelope * np.sin(2 * np.pi * 715 * t) + rng.normal(size=len(t)) * noise_sd
    path = tmp_path / "received.wav"
    wavfile.write(path, rate, np.rint(signal * (31000 / max(abs(signal)))).astype("<i2"))

    _, candidates = scan(open_capture(path), [], peak_limit=32, weak=True)
    hits = [r for r in candidates if abs(r["offset_hz"] - 715) < 8]
    assert any(abs(r["wpm"] - wpm) < 0.12 * wpm and abs(r["snr_proxy_db"] - snr) < 3 for r in hits)
    if jitter:
        assert any(r.get("search") == "weak-consensus" and r["clock_residual"] > 0.08 for r in hits)


def test_renamed_capture_still_masks_the_scored_channel(tmp_path):
    path = tmp_path / "renamed.wav"
    wavfile.write(path, 8000, np.zeros(16000, dtype="<i2"))
    capture = open_capture(path)
    capture_hash = "1" * 64
    r = dict(file="receiver-render.wav", sha256="2" * 64, sample_rate=8000,
             channel=dict(capture_sha256=capture_hash, offset_hz=703,
                          render_start_capture_seconds=14.5),
             clips=[dict(start_frame=800, end_frame=1600)])
    assert catalog_intervals([r], capture, capture_hash) == [(14.6, 14.7, 703)]
    assert not catalog_intervals([r], capture, "3" * 64)


def test_irregular_ranking_separates_weighting_and_jitter():
    # Every long mark is four units and intra-character gaps are all 0.8 units.
    widths = np.array([1, 4] * 4)
    gaps = np.array([0.8, 0.8, 3.5] * 3)
    stable = class_jitter(widths, gaps, dit=1)
    assert stable["element_jitter_proxy_pct"] == 0
    assert stable["jitter_support"] == 14
    varied = class_jitter(widths * np.array([0.8, 1.2, 1.2, 0.8] * 2), gaps, dit=1)
    assert varied["element_jitter_proxy_pct"] == 20
    assert class_jitter(widths[:2], gaps[:2], dit=1)["element_jitter_proxy_pct"] is None
