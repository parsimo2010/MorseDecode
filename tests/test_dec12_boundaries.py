import pytest

from benchmarks.cw.review.dec12.boundary_review import (
    BASE,
    PACKS,
    SEALED,
    judge,
    ledger,
    verify,
)


@pytest.mark.parametrize("stage", tuple(PACKS))
def test_frozen_copies(stage):
    import json

    sha, first, second = PACKS[stage]
    lock = json.loads(verify(BASE / f"{stage}-lock.json", sha).read_bytes())
    tasks = json.loads(verify(BASE / f"{stage}-key.json", lock["sha256"]).read_bytes())
    ids = {t["id"] for t in tasks}
    assert len(ids) == len(tasks) == lock["count"]
    assert SEALED[first] != SEALED[second]
    for name in (first, second):
        assert set(ledger(name, ids)) == ids


@pytest.mark.parametrize("bad", ["left", "right", "decision"])
def test_unanimous_gap_and_clocks(bad):
    expected = dict(left=".-", right="-", decision="join")
    a = dict(**expected, ok=True, kind="gap")
    assert judge("gap", expected, [a, a.copy()]) == "supported"
    assert judge("gap", expected, [a, dict(a, ok=False)]) == "uncertain"
    assert judge("gap", expected, [a, {**a, bad: "?"}]) == "disputed"


def test_pulse_must_agree():
    expected = dict(code="--.", decision="pulse")
    a = dict(**expected, kind="pulse", ok=True)
    assert judge("pulse", expected, [a, a.copy()]) == "supported"
    assert judge("pulse", expected, [a]) == "uncertain"
    assert judge("pulse", expected, [a, dict(a, code="--")]) == "disputed"
