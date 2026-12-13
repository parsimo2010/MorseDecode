"""Preserve sealed adjudication evidence, alternate transcripts and raw source downloads."""

import argparse
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from clips import CW
from pack_windows import read, sha, write

PROVIDERS = {
    "hand.mp4": "dod-23735-audio.wav",
    "347147.mp3": "freesound-347147-paddle.wav",
    "165450.mp3": "freesound-165450-offair.wav",
}


def mirror(source, dest):
    code = sha(source)
    if not dest.exists() or sha(dest) != code:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".partial")
        shutil.copyfile(source, tmp)
        if sha(tmp) != code:
            raise ValueError("Copy mismatch " + dest.name)
        tmp.replace(dest)
    return code


def provider_files(out, other):
    public = read(out / "manifests/recordings.json")
    lookup = {r["file"]: r for r in public["recordings"] if r["group"] == "public"}
    links = re.findall(
        r"\[\x60([^\x60]+)\x60\]\((https://[^)]+)\) \| \x60([0-9a-f]{64})\x60",
        (CW / "public-audio.md").read_text("utf8"),
    )
    if len(links) != 3:
        raise ValueError("Expected three hash-locked public sources")
    rows = []
    for name, url, digest in links:
        target = out / "downloads" / name
        src = lookup[PROVIDERS[name]]
        if mirror(other / "downloads" / name, target) != digest:
            raise ValueError("Public download hash mismatch")
        rows.append(
            dict(
                path=target.relative_to(out).as_posix(),
                url=url,
                sha256=digest,
                bytes=target.stat().st_size,
                rights=src["rights"],
                source_id=src["source_id"],
            )
        )
    write(out / "manifests/downloads.json", rows)


def earlier(path, out):
    original = read(CW / "corpus.json")
    approved = {c["pcm_sha256"]: c for r in original["recordings"] for c in r["clips"]}
    old = read(path)
    diff = []
    total = 0
    for r in old["recordings"]:
        for c in r["clips"]:
            total += 1
            current = approved[c["pcm_sha256"]]
            if c["text"] != current["text"]:
                diff.append(
                    dict(
                        clip_id=current["id"],
                        previous=c,
                        current_text=current["text"],
                        status="superseded",
                    )
                )
    if len(diff) != 1 or diff[0]["clip_id"] != "utah-20261119-124625-750160":
        raise ValueError("Unexpected early reading changes")
    write(
        out / "manifests/alternates.json",
        dict(compared=total, original_sha256=sha(path), differences=diff),
    )


def revision(folder):
    value = subprocess.check_output(
        ["git", "-C", str(folder), "rev-parse", "HEAD"], text=True
    ).strip()
    if not re.fullmatch("[a-f0-9]{40}", value):
        raise ValueError("No project revision")
    return value


def evidence(cw, out):
    base = out / "evidence"
    files = {}

    def include(src, relative):
        target = base / relative
        files[target.relative_to(out).as_posix()] = mirror(src, target)

    for src in sorted((CW / "review").rglob("*")):
        if not src.is_file() or not src.name.endswith(
            (".json", ".jsonl", ".csv", ".tsv", ".gz", ".xz", ".001", ".002", ".md")
        ):
            continue
        if ".tar." in src.name:
            with tarfile.open(src) as f:
                if any(
                    m.issym()
                    or m.islnk()
                    or m.name.lower().endswith(
                        (".mp3", ".wav", ".flac", ".mp4", ".cf32", ".raw", ".png")
                    )
                    for m in f
                ):
                    raise ValueError("Unexpected review archive content")
        include(src, Path("MorseDecode") / src.relative_to(CW))
    for name in (
        "corpus.json",
        "expanded.json",
        "expanded-sources.json",
        "public-audio.md",
        "synthetic/corpus.json",
        "synthetic/parents.tsv",
    ):
        include(CW / name, Path("MorseDecode") / name)
    for area in ["greedy-field", "receiver-views", "continuous-field", "local-carriers"]:
        for src in sorted((cw / "benchmarks" / area).glob("*.json*")):
            if src.name.endswith(
                (".json.gz", "-whole-window-turns.json", "-sources.json")
            ) or src.name in ("rf-map.json", "rf-sessions.json", "edge-cases.json", "sources.json"):
                include(src, Path("CWformer") / src.relative_to(cw))
    for doc in read(out / "manifests/sessions.json").values():
        path = Path(doc["relative_path"])
        if sha(cw / path) != doc["input_sha256"]:
            raise ValueError("Historical manifest changed")
        include(cw / path, Path("CWformer") / path)
    for area, names in {
        "greedy-risk": ["received-pool.json", "published-20m.json"],
        "field5": ["verified-edges.json", "test-edges.json", "scoring.md", "protocol.md"],
    }.items():
        for name in names:
            src = cw / "benchmarks" / area / name
            include(src, Path("CWformer") / src.relative_to(cw))
    for band in ("20m", "40m"):
        for phase in ("train", "valid"):
            folder = cw / "runs" / ("new-" + band) / phase
            for src in sorted(folder.glob("*.json")):
                include(src, Path("CWformer") / src.relative_to(cw))
    for src in [
        cw / "runs" / "strict-field" / "historical-edge-audit" / "map.json",
        cw / "runs" / "receiver-views" / "contests" / "training.json",
    ]:
        include(src, Path("CWformer") / src.relative_to(cw))
    if set(files) != {p.relative_to(out).as_posix() for p in base.rglob("*") if p.is_file()}:
        raise ValueError("Stale evidence in output")
    write(
        out / "manifests/evidence.json",
        dict(files=files, repositories=dict(MorseDecode=revision(CW), CWformer=revision(cw))),
    )


def tools(cw, out):
    base = out / "tools"
    for name in ["cw_search.py", "find_cw.py"]:
        mirror(CW.parents[1] / ".agents/skills/find-cw/scripts" / name, base / name)
    mirror(cw / "LICENSE", base / "CWformer-LICENSE")
    mirror(Path(__file__).parent / "dataset-card.md", out / "README.md")
    mirror(Path(__file__).parent / "attributes.txt", out / ".gitattributes")
    for name in ["reconstruct.py", "rar.cjs", "verify.py", "read_cw.py"]:
        mirror(Path(__file__).parent / name, base / name)
    mirror(CW / "prepare_public_audio.py", base / "prepare_public_audio.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cw", type=Path)
    parser.add_argument("other", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--original", type=Path, default=Path.home() / "CW-Benchmark-2026-11-19/corpus.json"
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=["evidence", "tools", "originals"],
        default=["evidence", "tools", "originals"],
    )
    a = parser.parse_args()
    if "originals" in a.only:
        provider_files(a.out, a.other)
        earlier(a.original, a.out)
    if "evidence" in a.only:
        evidence(a.cw, a.out)
    if "tools" in a.only:
        tools(a.cw, a.out)
    print("Finished", a.only)
