import hashlib

import numpy as np
import pytest

from benchmarks.cw.review.dec12.restore import cut, find_cw, render


def test_recover_exact_audio_from_original_grid(tmp_path):
    (tmp_path / "audio").mkdir()
    t = np.arange(3 * 48000) / 48000
    x = (np.exp(2j * np.pi * 550 * t) * ((t % 0.3) < 0.18)).astype("F")
    spec, n = find_cw.dsp.fft_block(x)
    pcm, _ = find_cw.dsp.render(spec, n, 550 * n, 24000, 240)
    ch = dict(
        tone_hz=700,
        fft_seconds=n,
        receiver_bin=550 * n,
        filter_hz=240,
        review_id=hashlib.sha256(b"8000/2/" + pcm).hexdigest(),
    )
    k = "r12-" + "4" * 20
    c = dict(
        id=k, start_frame=1525, end_frame=17540, pcm_sha256=hashlib.sha256(pcm[3050:35080]).hexdigest()
    )
    r = dict(id="test", channel=ch, sample_rate=8000, frames=24000, clips=[c])
    recovered, width = render(x, r)
    assert cut(recovered, width, r, tmp_path) == 1
    assert (tmp_path / "audio" / (k + ".wav")).read_bytes()[44:] == pcm[3050:35080]
    assert cut(recovered, width, r, tmp_path) == 1
    ch["receiver_bin"] += n
    with pytest.raises(ValueError, match="blinded"):
        cut(recovered, width, r, tmp_path)
    ch["receiver_bin"] -= n
    c["id"] = "../other"
    with pytest.raises(ValueError, match="Invalid CW"):
        cut(recovered, width, r, tmp_path)
    with pytest.raises(ValueError, match="duration"):
        render(x[:-60], r)
