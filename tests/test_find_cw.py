"""Exercise the installed finder at native sample clocks, tile joins and frequency boundaries."""

import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

FINDER = Path(__file__).resolve().parents[1] / ".agents/skills/find-cw/scripts"
sys.path.insert(0, str(FINDER))
import cw_search as dsp
import find_cw as finder
from locate import locate


def test_unknown_raw_needs_format(tmp_path):
    file = tmp_path / "source.raw"
    file.write_bytes(b"12345678")
    with pytest.raises(ValueError, match="--mode"):
        finder.identify(file)
    with pytest.raises(ValueError, match="sample rate"):
        finder.identify(file, "cf32")
    assert finder.identify(file, "cf32", 48000)["frames"] == 1


def test_native_samples_phase_and_frequency_seams(tmp_path):
    rate = 125000
    samples = np.arange(rate * 3 + 77)
    hz = 20836
    x = np.exp(2j * np.pi * hz * samples / rate)
    file = tmp_path / "gqrx_20260217_000000_7050000_125000_fc.raw"
    file.write_bytes(x.astype("<c8").tobytes())
    item = finder.identify(file)
    item.update(streams=[0], partition=[[0, len(x), "train"]])
    finder.check_registry(item)
    finder.prepare(file, item, tmp_path)
    assert len(finder.slices(item)) == 3
    interval = [r for r in finder.slices(item) if r[1] <= hz < r[2]]
    assert len(interval) == 1
    center = interval[0][0]
    result = finder.channelized(file, item, tmp_path, 0, center, 0, 3 * 48000)
    expected = np.exp(2j * np.pi * (hz - center) * np.arange(len(result)) / 48000)
    z = result[1000:-1000] - expected[1000:-1000]
    assert np.max(abs(z)) < 0.002
    # A continuous tone at the frequency seam remains a candidate in one slice.
    _, n, chosen, _ = finder.detect(result)
    assert any(abs(center + k / n - hz) < 1 for k, *_ in chosen)


@pytest.mark.parametrize(("mode", "rate", "hz"), [("audio", 8000, 655), ("iq", 48000, -13255)])
def test_irregular_weak_audio_and_blind_packing(tmp_path, mode, rate, hz):
    rng = np.random.default_rng(692)
    t = np.arange(rate * 7) / rate
    envelope = np.zeros_like(t)
    p = 0.7
    for width in [0.24, 0.084, 0.167, 0.08, 0.35, 0.106, 0.33, 0.19, 0.16, 0.19, 0.225, 0.073, 0.251]:
        envelope[round(p * rate) : round((p + width) * rate)] = 1
        p += width + rng.uniform(0.03, 0.24)
    y = 0.7 * envelope * np.exp(2j * np.pi * (hz * t + 0.04 * t * t + 0.15 * np.sin(t * 2)))
    y += rng.normal(size=len(t)) + 1j * rng.normal(size=len(t))
    y *= 0.1
    file = tmp_path / "input.wav"
    sf.write(
        file, y.real if mode == "audio" else np.stack([y.real, y.imag], axis=1), rate, subtype="PCM_16"
    )
    info = finder.identify(file, mode)
    info.update(streams=[0], partition=[[0, len(t), "train"]])
    out = tmp_path / "out"
    finder.check_registry(info)
    for folder in ["tiles", "blind/audio"]:
        (out / folder).mkdir(parents=True)
    finder.store_json(out / "captures.json", [info])
    (task,) = finder.jobs(tmp_path, out, info, 0.95)
    key, n = finder.survey(task)
    assert n > 0
    assert finder.survey(task) == (key, n)
    finder.seal(out, [info], 0.95, True)
    with gzip.open(out / "survey.jsonl.gz") as f:
        data = json.loads(f.readline())
    near = [c for c in data["channels"] if abs(c["k"] / data["n"] - hz) < 8]
    assert len(near) >= 1 and all(c["pitch"] == 700 for c in near)
    (hit,) = locate(out, near[0]["id"], 8000, 700.5)
    assert hit["native_frame"] == rate and hit["in_core"]
    assert hit["estimated_offset_hz"] == pytest.approx(near[0]["k"] / data["n"] + 0.5)
    with pytest.raises(ValueError, match="outside"):
        locate(out, near[0]["id"], -1)
    assert (out / "blind/ready").exists()
    for path in (out / "blind/audio").iterdir():
        raw = path.read_bytes()
        assert len(raw) == 44 + 7 * 8000 * 2
        assert hashlib.sha256(b"8000/2/" + raw[44:]).hexdigest() == path.stem
        assert file.name.encode() not in raw[:44]


def test_guard_and_coverage(tmp_path):
    source = dict(
        file="a.wav",
        sha256="1" * 64,
        rate=48000,
        mode="iq",
        frames=48000 * 112,
        streams=[0],
        channels=2,
        partition=[
            [0, 48000 * 50, "train"],
            [48000 * 50, 48000 * 60, "guard"],
            [48000 * 60, 48000 * 112, "valid"],
        ],
    )
    finder.check_registry(source)
    tasks = list(finder.jobs(tmp_path, tmp_path, source, 0.95))
    assert sum(t[8] - t[7] for t in tasks) == source["frames"]
    for task in tasks:
        a, b, split = task[9:12]
        assert any(lo <= a < b <= hi and split == part for lo, hi, part in source["partition"])
    source["partition"][1][0] += 1
    with pytest.raises(ValueError):
        finder.check_registry(source)
    assert dsp.RATE == 48000


def test_signal_checks_include_extremes_and_uncertain_coincidences():
    import check_sensitivity as check

    rng = np.random.default_rng(43)
    for speed in (3, 96):
        for style in check.STYLES:
            y, count, drift = check.keyed(rng, speed, 6, style)
            assert len(y) == 6 * dsp.RATE and count >= 1 and abs(drift) <= 6
            assert np.max(np.abs(y)) > 0.2
    tag = dict(style="bug", snr=-8, speed=55, seconds=6)
    report = check.summarize(
        [
            dict(tag, background=False, first_hit="burst"),
            dict(tag, background=True, first_hit="primary"),
            dict(tag, background=False, first_hit=None),
        ]
    )
    assert report["all"] == report["SNR -8"]
    assert report["all"]["free_hit"] == 1
    assert report["all"]["free"] == 2
    assert report["bug"]["hit"] == 2
    assert report["bug"]["unmodified"] == 1


def test_sensitivity_cannot_overwrite_or_use_unassigned_audio(tmp_path, monkeypatch):
    import check_sensitivity as check

    signal = np.zeros(8000 * 41, dtype=np.float32)
    path = tmp_path / "quiet.wav"
    sf.write(path, signal, 8000)
    src = finder.identify(path)
    src.update(streams=[0], partition=[[0, len(signal), "valid"]])
    manifest = tmp_path / "source.json"
    finder.store_json(manifest, [src])
    out = tmp_path / "test.json"
    monkeypatch.setattr(sys, "argv", ["check", str(path), str(manifest), str(out)])
    with pytest.raises(SystemExit):
        check.main()
    assert not out.exists()
    out.write_bytes(b"original")
    with pytest.raises(SystemExit):
        check.main()
    assert out.read_bytes() == b"original"
