"""Local-only and provider-source indexes share the same audit trail."""

import json

import pytest

from benchmarks.cw.review.dec12 import publish


def test_missing_required_group():
    groups = [("hdsdr", ["a"]), ("external", ["b"]), ("historical", ["c"])]
    assert publish.cumulative_stages(["hdsdr", "historical"], groups) == ["spot", "a", "b", "c"]
    assert publish.cumulative_stages(["hdsdr"], groups) == ["spot", "a"]
    with pytest.raises(ValueError, match="hdsdr"):
        publish.cumulative_stages(["historical"], groups)


def test_local_projection_verifies_entire_chain(tmp_path, monkeypatch):
    clips = []
    previous = None
    for i, name in enumerate(("hdsdr", "external", "historical")):
        folder = tmp_path / f"part{i}"
        folder.mkdir()
        audit = folder / "audit.json"
        publish.write(audit, {"id": i})
        clips.append({"id": i, "part": name})
        record = dict(audit=publish.digest(audit), previous=previous, clips=clips)
        publish.write(folder / "withhold.json", record)
        previous = publish.digest(folder / "withhold.json")
    monkeypatch.setattr(publish, "audit_stages", lambda names: ["part0", "part1", "part2"])
    selected = ["hdsdr", "historical"]
    local, n = publish.exclusions_for_index(tmp_path, selected)
    data = json.loads(local.read_bytes())
    assert n == 2
    assert data == dict(cumulative=previous, omitted=["external"], clips=clips[::2])
    full, n = publish.exclusions_for_index(tmp_path, selected + ["external"])
    assert n == 3 and publish.digest(full) == previous
    with pytest.raises(ValueError, match="omits"):
        publish.exclusions_for_index(tmp_path, ["hdsdr"])
    publish.write(tmp_path / "part1" / "audit.json", {"changed": True})
    with pytest.raises(ValueError, match="changed"):
        publish.exclusions_for_index(tmp_path, selected)
