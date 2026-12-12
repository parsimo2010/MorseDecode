"""Install and verify the larger blind-review WAV packs referenced by an expanded catalog."""

import argparse
import gzip
import hashlib
import json
import shutil
import tempfile
import wave
import zipfile
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
BASE = "https://github.com/parsimo2010/MorseDecode/releases/download"


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def archive(asset, tag, cache, offline):
    name = asset["asset"]
    if Path(name).name != name or "/" in name or "\\" in name or not name.endswith(".zip"):
        raise ValueError("Invalid asset name")
    file = cache / name
    if not file.is_file():
        if offline:
            raise FileNotFoundError(file)
        url = f"{BASE}/{quote(tag, safe='')}/{quote(name)}"
        print(f"Downloading {name}", flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            dst = Path(temp) / "download"
            with urlopen(url, timeout=180) as response, dst.open("wb") as out:
                shutil.copyfileobj(response, out, 1 << 20)
            if dst.stat().st_size != asset["size"] or digest(dst) != asset["sha256"]:
                raise ValueError("Downloaded checksum mismatch for " + name)
            dst.replace(file)
    elif file.stat().st_size != asset["size"] or digest(file) != asset["sha256"]:
        raise ValueError("Cached file checksum mismatch for " + name)
    return file


def validate(raw, info):
    with wave.open(BytesIO(raw), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()) != (
            1,
            2,
            8000,
            info[0],
        ):
            raise ValueError("Changed audio format")
        if hashlib.sha256(f.readframes(f.getnframes())).hexdigest() != info[1]:
            raise ValueError("Wrong audio content")


def fetch(catalog, cache, offline=False, verify_only=False):
    root = catalog.parent
    parts = json.loads(catalog.read_bytes())["parts"]
    installed = 0
    for part in parts:
        if part["format"] == "json":
            path = (root / part["path"]).resolve()
            if (
                not path.is_relative_to(root.resolve())
                or hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                != part["sha256"]
            ):
                raise ValueError("Changed original catalog")
            continue
        path = (root / part["path"]).resolve()
        if not path.is_relative_to(root.resolve()) or digest(path) != part["sha256"]:
            raise ValueError("Changed reference manifest")
        manifest = path.with_name(path.name.removesuffix("-catalog.jsonl.gz") + "-audio.json")
        if not manifest.exists():
            raise ValueError(
                "No redistribution pack for " + path.name + ". Reconstruct from the source inventory."
            )
        data = json.loads(manifest.read_bytes())
        if data["catalog"] != part["sha256"]:
            raise ValueError("Audio pack has a different transcript lock")
        expected = {}
        with gzip.open(path, "rb") as f:
            for record in map(json.loads, f):
                for c in record["clips"]:
                    cid = c["id"]
                    if not cid.startswith("r12-") or not all(x in "0123456789abcdef" for x in cid[4:]):
                        raise ValueError("Invalid clip name")
                    name = f"audio/{cid}.wav"
                    if name in expected:
                        raise ValueError("Duplicate clip")
                    expected[name] = (c["end_frame"] - c["start_frame"], c["pcm_sha256"])
        names = list(expected)
        if len(names) != part["clips"]:
            raise ValueError("Incomplete catalog part")
        offset = 0
        for item in data["files"]:
            members = names[offset : offset + item["count"]]
            needed = set()
            for name in members:
                dst = root / name
                if not dst.is_file():
                    needed.add(name)
                else:
                    validate(dst.read_bytes(), expected[name])
            if needed and verify_only:
                raise FileNotFoundError(f"Missing {len(needed)} WAVs from {item['asset']}")
            if needed:
                cache.mkdir(parents=True, exist_ok=True)
                file = archive(item, data["tag"], cache, offline)
                with zipfile.ZipFile(file) as z:
                    if z.namelist() != members:
                        raise ValueError("Wrong archive members or order")
                    (root / "audio").mkdir(parents=True, exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=root / "audio") as stage:
                        tmp = Path(stage) / "verified"
                        for name in members:
                            if name not in needed:
                                continue
                            if z.getinfo(name).file_size != 44 + expected[name][0] * 2:
                                raise ValueError("Unexpected WAV length")
                            raw = z.read(name)
                            validate(raw, expected[name])
                            dst = root / name
                            if dst.exists():
                                validate(dst.read_bytes(), expected[name])
                            else:
                                tmp.write_bytes(raw)
                                tmp.replace(dst)
            offset += len(members)
            installed += len(members)
            print("Verified", item["asset"], len(members), flush=True)
        if len(names) != offset:
            raise ValueError("Audio packs do not cover the complete manifest")
    return installed


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog", type=Path, default=HERE / "expanded.json")
    p.add_argument("--cache", type=Path, default=Path.home() / ".cache/morsedecode")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--verify-only", action="store_true")
    args = p.parse_args()
    print("Verified extension WAVs", fetch(args.catalog, args.cache, args.offline, args.verify_only))


if __name__ == "__main__":
    main()
