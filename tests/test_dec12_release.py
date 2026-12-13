import hashlib
import json
import zipfile

import pytest

from benchmarks.cw.review.dec12 import publication_audit as audit


def sample(root):
    name = "primary-evidence-01.zip"
    f = root / name
    data = b"reviewed"
    with zipfile.ZipFile(f, "w") as a:
        a.writestr("ledger", data)
    part = dict(
        asset=name,
        members=dict(ledger=hashlib.sha256(data).hexdigest()),
        size=f.stat().st_size,
        sha256=audit.digest(f),
    )
    origin = root / "primary-evidence.json"
    origin.write_text(json.dumps(dict(tag=audit.TAG, parts=[part])))
    return name, part, origin


def test_closed_set(tmp_path):
    name, part, _ = sample(tmp_path)
    files = audit.manifest(tmp_path, databases=False)
    assert audit.verify(files, tmp_path)["count"] == 1
    row = dict(state="uploaded", name=name, digest="sha256:" + part["sha256"], size=part["size"])
    audit.compare(files, [row])
    for wrong in (
        [],
        [row, row],
        [row, dict(row, name="old.zip")],
        [dict(row, state="pending")],
        [dict(row, digest="bad")],
        [dict(row, size=1)],
    ):
        with pytest.raises(ValueError):
            audit.compare(files, wrong)
    with pytest.raises(ValueError):
        audit.verify_file(tmp_path / name, dict(part, members=dict(ledger="invalid")))


def test_unexpected_archive(tmp_path):
    name, part, p = sample(tmp_path)
    for changed in ("../bad.zip", "external-extra-audio-001.zip", "bad.bin", "a\\b.zip"):
        p.write_text(json.dumps(dict(tag=audit.TAG, parts=[dict(part, asset=changed)])))
        with pytest.raises(ValueError):
            audit.manifest(tmp_path, databases=False)
    p.write_text(json.dumps(dict(tag=audit.TAG, parts=[part, part])))
    with pytest.raises(ValueError):
        audit.manifest(tmp_path, databases=False)
    p.write_text(json.dumps(dict(tag="wrong", parts=[part])))
    with pytest.raises(ValueError):
        audit.manifest(tmp_path, databases=False)


def test_database_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "LIBRARY", tmp_path)
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    d = tmp_path / "bundle"
    d.mkdir()
    index = tmp_path / "expanded.json"
    index.write_text(json.dumps(dict(parts=[dict(clips=7), dict(clips=2)], withhold=dict(clips=1))))
    for name in ("corpus.sqlite3", "inputs.jsonl", "corpus.json"):
        (d / name).write_bytes(name.encode())
    ok = dict(
        db=audit.digest(d / "corpus.sqlite3"),
        inputs=audit.digest(d / "inputs.jsonl"),
        catalog=audit.digest(d / "corpus.json"),
        index=audit.digest(index),
        rows=dict(clips=8),
    )
    lock = d / "verified.json"
    audit.write(lock, ok)
    audit.package("expanded", d, tmp_path / "assets")
    assert audit.load_json(tmp_path / "expanded-database.json")["verified"] == ok
    audit.write(lock, dict(ok, rows=dict(clips=9)))
    with pytest.raises(ValueError, match="count"):
        audit.package("expanded", d, tmp_path / "assets")
    audit.write(lock, ok)
    (d / "inputs.jsonl").write_text("changed")
    with pytest.raises(ValueError, match="changed"):
        audit.package("expanded", d, tmp_path / "assets")
