import hashlib
import json

import pytest

from benchmarks.cw import benchmark
from benchmarks.cw.review.dec12.corroboration import Confidence, veto
from benchmarks.cw.review.dec12.spot_check import LEDGERS, SPOT


def test_verified_spot_check():
    audit = json.loads((SPOT / "audit.json").read_bytes())
    for name, code in LEDGERS.items():
        assert hashlib.sha256((SPOT / (name + ".jsonl")).read_bytes()).hexdigest() == code
    assert audit["counts"] == dict(confirmed=42, uncertain=10, disputed=4)
    withheld = json.loads((SPOT / "withhold.json").read_bytes())
    assert withheld["audit"] == hashlib.sha256((SPOT / "audit.json").read_bytes()).hexdigest()
    ids = {c["id"] for c in audit["clips"] if c["decision"] != "confirmed"}
    assert ids == {c["id"] for c in withheld["clips"]}


def test_withhold_strict_and_nonmutating():
    a = dict(id="a", text="A", pcm_sha256="a" * 64)
    b = dict(id="b", text="B", pcm_sha256="b" * 64)
    c = dict(id="c", text="C", pcm_sha256="c" * 64)
    rec = [dict(id="r1", clips=[a, b]), dict(id="r2", clips=[c])]
    assert benchmark.withhold(rec, [a, c]) == [dict(id="r1", clips=[b])]
    assert len(rec[0]["clips"]) == 2
    for invalid in ([a, a], [dict(a, text="C")], [dict(a, id="u")], [dict(a, pcm_sha256="f" * 64)]):
        with pytest.raises(ValueError):
            benchmark.withhold(rec, invalid)


def test_threshold():
    c = Confidence(dict(features=["x"], intercept=0, trees=[[[0, 0.2, 1, 2], [-5.0], [5.0]]]))
    assert c.score(dict(x=0.2)) < 0.01
    assert c.score(dict(x=0.21)) > 0.99


def test_veto_interrupts_reference():
    keys = [
        dict(
            pattern=".-",
            symbol="A",
            marks=[[i, i + 0.05], [i + 0.1, i + 0.25]],
            gap="joint",
            space=False,
            unit=0.05,
        )
        for i in (0, 0.4, 0.8, 1.2, 1.6)
    ]
    group = dict(
        keys=keys,
        stats=dict(contrast_db=12, carrier_peak_db=21, troughs=0.9, phase_hz=1.5),
        witnesses=["cd"] * 5,
    )
    obs = list(veto(group, [1, 1, 0.90, 1, 1], 0.99))
    assert [g["text"] for g in obs] == ["AA", "AA"]
    assert all(len(g["keys"]) == len(g["witnesses"]) == len(g["confidence"]) for g in obs)
    with pytest.raises(ValueError):
        list(veto(group, [1, 1], 0.99))
