"""Contributions from distinct independent pairs carry separate provenance."""

import pytest

from benchmarks.cw.review.dec12.extract import descriptor


def test_repeated_channel_across_review_studies(tmp_path):
    src = dict(file="HDSDR.wav", rate=48000, frames=48000, sha256="a" * 64)
    c = dict(
        source=src["sha256"],
        first=0,
        stop=48000,
        stream=0,
        id="b" * 64,
        center=0,
        k=100,
        n=1,
        tuning=100,
        lo=0,
        hi=48000,
        width=240,
        gain=1,
        pack="deep",
        search="coherent",
        split="train",
    )
    f = tmp_path / "render.wav"
    f.write_bytes(b"checked elsewhere")
    original = descriptor(src, c, f)
    assert "reader_study" not in original["channel"]
    ids = {original["id"]}
    for name in ("quiet", "swing", "integrated"):
        candidate = descriptor(src, dict(c, reader_study=name), f)
        assert candidate["channel"] == dict(original["channel"], reader_study=name)
        assert candidate["id"] not in ids
        assert candidate["sha256"] == original["sha256"]
        ids.add(candidate["id"])
    with pytest.raises(ValueError, match="reader study"):
        descriptor(src, dict(c, reader_study=":"), f)
