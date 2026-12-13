"""Preserve byte-identical originals and pin external inputs to verifiable upstream locators."""

import argparse
import hashlib
from pathlib import Path

from pack_windows import REVIEW, read, sha, write

GROUPS = ("hdsdr", "legacy", "wide", "public", "noise", "external")
CHUNK = 1 << 30


def upstream(cw):
    tables = [
        ("contests", "receiver-views/contest-sources"),
        ("replication", "receiver-views/replication-sources"),
        ("conversations", "continuous-field/sources"),
        ("archive", "greedy-field/sources"),
        ("quadrature", "local-carriers/rf-sessions"),
    ]
    rows = {}
    for family, path in tables:
        for r in read(cw / "benchmarks" / (path + ".json")):
            row = {
                k: r[k]
                for k in (
                    "url",
                    "member",
                    "archive_sha256",
                    "sha256",
                    "filename",
                    "page",
                    "provenance",
                    "playback_sha256",
                    "center_hz",
                    "survey_shift_hz",
                )
                if k in r
            }
            if family == "conversations":
                row.update(
                    url="https://drive.usercontent.google.com/download?id="
                    + r["id"]
                    + "&export=download",
                    page="https://drive.google.com/file/d/" + r["id"] + "/view",
                )
                if r["path"] != r["downloaded_path"]:
                    row.update(decode="ffmpeg-float")
            rows[family, r["id"]] = row
    return rows


def parts(src, record, out, cache):
    stamp = record["sha256"]
    name = record["file"]
    state = cache / "raw" / (stamp + ".json")
    if state.exists():
        stored = read(state)
        if (
            stored["sha256"] != stamp
            or stored["file"] != name
            or stored["bytes"] != src.stat().st_size
        ):
            raise ValueError("Staged source conflicts with registry")
        for r in stored["parts"]:
            if (out / r["path"]).stat().st_size != r["size"]:
                raise ValueError("Staged part changed")
        return stored
    if src.name != name or not src.is_file():
        raise FileNotFoundError(src)
    size = src.stat().st_size
    target = out / "originals" / stamp[:12]
    target.mkdir(parents=True, exist_ok=True)
    details = []
    code = hashlib.sha256()
    with src.open("rb") as f:
        for i, offset in enumerate(range(0, size, CHUNK)):
            p = target / (name if size <= CHUNK else name + f".part{i:04d}")
            tmp = p.with_suffix(p.suffix + ".tmp")
            digest = hashlib.sha256()
            remaining = min(size - offset, CHUNK)
            with tmp.open("wb") as dest:
                while remaining:
                    data = f.read(min(4 << 20, remaining))
                    if not data:
                        raise ValueError("Unexpected EOF")
                    code.update(data)
                    dest.write(data)
                    digest.update(data)
                    remaining -= len(data)
            if sha(tmp) != digest.hexdigest():
                raise ValueError("Changed source chunk")
            tmp.replace(p)
            details.append(
                dict(
                    path=p.relative_to(out).as_posix(),
                    offset=offset,
                    size=p.stat().st_size,
                    sha256=digest.hexdigest(),
                )
            )
    if code.hexdigest() != stamp:
        raise ValueError("Original differs from locked bytes: " + name)
    result = dict(sha256=stamp, file=name, bytes=size, parts=details)
    write(state, result)
    return result


def source_rows(cw, other, md, hdsdr, out, cache):
    folders = {
        "hdsdr": hdsdr,
        "legacy": md / "recordings",
        "wide": md / "recordings",
        "public": other / "public-pcm",
        "noise": cw / "recordings",
        "external": other / "external-pcm",
    }
    upstreams = upstream(cw)
    public = {
        r["file"]: r
        for r in read(md / "benchmarks/cw/corpus.json")["recordings"]
        if r["usage"] == "holdout"
    }
    entries = []
    for group in GROUPS:
        for r in read(REVIEW / (group + "-captures.json")):
            key = r["file"]
            path = folders[group] / key
            item = dict(r, group=group, source_id=r["sha256"], distributed=group != "external")
            if group == "external":
                m = upstreams.pop((r["family"], r["event"]))
                m.setdefault("sha256", r["original_sha256"])
                if (
                    not m["url"].startswith("https://")
                    and not m["url"].startswith("http://")
                    or m.get("playback_sha256", m["sha256"]) != r["original_sha256"]
                ):
                    raise ValueError("Upstream identity mismatch")
                if sha(cw / r["original_path"]) != r["original_sha256"] or sha(path) != r["sha256"]:
                    raise ValueError("Missing original or preparation mismatch")
                if (
                    "decode" in m
                    and sha((cw / r["original_path"]).with_suffix(".mp3")) != m["sha256"]
                ):
                    raise ValueError("Unverified container")
                item.update(
                    upstream=m,
                    rights="upstream reference only",
                    parts=[],
                    bytes=path.stat().st_size,
                )
            else:
                data = parts(path, r, out, cache)
                item.update(data, rights="user collection")
                if group == "public":
                    p = public[key]
                    if p["sha256"] != r["sha256"] or p.get("license") != "CC0-1.0":
                        raise ValueError("Unknown public source")
                    item.update(
                        rights=p["license"],
                        upstream=dict(
                            url=p["source_url"], source=p["source"], notes=p.get("audio_notes")
                        ),
                    )
            entries.append(item)
            print(len(entries), group, key, item["bytes"], flush=True)
    if upstreams or len({r["source_id"] for r in entries}) != 98 or len(entries) != 98:
        raise ValueError("Unexpected capture inventory")
    # The previous benchmark also has a seeded noise variant. It does not
    # constitute a new recording or another physical survey.
    qrn = next(r for r in public.values() if r["id"].endswith("-qrn"))
    variant = parts(folders["public"] / qrn["file"], qrn, out, cache)
    variant.update(
        source_id=public["freesound-165450-offair.wav"]["sha256"],
        rights=qrn["license"],
        notes=qrn["audio_notes"],
    )
    return dict(recordings=entries, derived=[variant])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cw", type=Path)
    p.add_argument("other", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("cache", type=Path)
    p.add_argument("--hdsdr", type=Path, default=Path.home() / "Documents/HDSDR")
    a = p.parse_args()
    result = source_rows(a.cw, a.other, Path.cwd(), a.hdsdr, a.out, a.cache)
    write(a.out / "manifests/recordings.json", result)
    print("verified", len(result["recordings"]))
