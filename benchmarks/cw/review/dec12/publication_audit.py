"""Package a verified SQLite export and independently reconcile release assets."""

import argparse
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

from .evidence_package import write_part
from .publish import LIBRARY, TAG, write
from .resolve import load_json
from .survey import ROOT, digest

REPO = "parsimo2010/MorseDecode"
DATABASES = ("expanded", "expanded-sources")


def package(name, directory, assets):
    if name not in DATABASES:
        raise ValueError(name)
    sql = directory / "corpus.sqlite3"
    lines = directory / "inputs.jsonl"
    ok = directory / "verified.json"
    lock = load_json(ok)
    if any(
        digest(path) != lock[key]
        for path, key in (
            (LIBRARY / (name + ".json"), "index"),
            (sql, "db"),
            (lines, "inputs"),
            (directory / "corpus.json", "catalog"),
        )
    ):
        raise ValueError("Database changed since comparison with reference and WAVs")
    index = load_json(LIBRARY / (name + ".json"))
    expected = sum(r["clips"] for r in index["parts"]) - index["withhold"]["clips"]
    if expected != lock["rows"]["clips"]:
        raise ValueError("Row count mismatch")
    assets.mkdir(exist_ok=True, parents=True)
    asset = assets / (name + "-database.zip")
    item = write_part(asset, {f.name: f for f in (sql, lines, ok)})
    write(ROOT / (name + "-database.json"), dict(tag=TAG, parts=[item], verified=lock))
    print(item["asset"], item["size"], item["sha256"])


def entries(root, *, databases=True):
    for p in sorted(root.glob("readers-*.json")) + sorted(root.glob("*-evidence.json")):
        yield p
    for pattern in ("*-audio.json", "*-decisions.json"):
        yield from sorted((root / "accepted").glob(pattern))
    if databases:
        for name in DATABASES:
            yield root / (name + "-database.json")


def manifest(root=ROOT, *, databases=True):
    published = {}
    for path in entries(root, databases=databases):
        record = load_json(path)
        if record.get("tag", TAG) != TAG:
            raise ValueError("Unexpected release tag")
        for asset in record.get("files", record.get("parts", [record])):
            name = asset["asset"]
            if not name.endswith(".zip") or Path(name).name != name or "\\" in name or "/" in name:
                raise ValueError("Nonlocal archive name")
            if name in published:
                raise ValueError("Repeated release entry " + name)
            if "external" in name and "-audio-" in name:
                raise ValueError("Externally hosted audio cannot be included")
            published[name] = (path.relative_to(root).as_posix(), asset)
    if not published:
        raise ValueError("Empty manifest")
    return published


def compare(expected, remote):
    items = {r["name"]: r for r in remote}
    if len(items) != len(remote) or set(expected) != set(items):
        raise ValueError(
            f"Repeated or inconsistent assets {sorted(set(expected).symmetric_difference(items))}"
        )
    for name, (_, info) in expected.items():
        item = items[name]
        if (
            item["state"] != "uploaded"
            or info["size"] != item["size"]
            or "sha256:" + info["sha256"] != item["digest"]
        ):
            raise ValueError("Wrong uploaded file " + name)


def hosted():
    def api(path):
        return json.loads(subprocess.check_output(["gh", "api", "repos/" + REPO + "/releases/" + path]))

    # Look up drafts by numeric release ID as the tag can be pending.
    release = json.loads(
        subprocess.check_output(
            ["gh", "release", "view", TAG, "--repo", REPO, "--json", "databaseId,isDraft"]
        )
    )
    all_assets = []
    page = 1
    while True:
        result = api(str(release["databaseId"]) + "/assets?per_page=100&page=" + str(page))
        all_assets.extend(result)
        if len(result) < 100:
            break
        page += 1
    return all_assets, release["isDraft"]


def verify_file(path, info):
    if path.stat().st_size != info["size"] or digest(path) != info["sha256"]:
        raise ValueError("Changed release file " + str(path))
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive member")
        if "members" in info:
            if set(info["members"]) != set(names):
                raise ValueError("Different archive members")
            for key, stamp in info["members"].items():
                if key.endswith((".wav", ".flac", ".mp3")):
                    raise ValueError("Unexpected audio among review assets")
                with archive.open(key) as raw:
                    if hashlib.file_digest(raw, "sha256").hexdigest() != stamp:
                        raise ValueError("Wrong member " + key)
        elif not (
            len(names) == info["count"]
            and all(key.startswith("audio/r12-") and key.endswith(".wav") for key in names)
        ):
            raise ValueError("Missing or unexpected audio")
        # fetch_audio additionally binds unpacked WAVs to each clip's PCM digest.
        return len(names)


def verify(expected, assets=None):
    result = {}
    for name, (location, info) in sorted(expected.items()):
        if assets:
            verify_file(assets / name, info)
        result[name] = dict(
            manifest=location,
            sha256=info["sha256"],
            size=info["size"],
            members=len(info["members"]) if "members" in info else info["count"],
        )
    return dict(
        tag=TAG,
        repository=REPO,
        count=len(result),
        size=sum(r["size"] for r in result.values()),
        assets=result,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("database")
    d.add_argument("name", choices=DATABASES)
    d.add_argument("directory", type=Path)
    d.add_argument("assets", type=Path)
    check = sub.add_parser("check")
    check.add_argument("--local", type=Path)
    check.add_argument("--hosted", action="store_true")
    check.add_argument("--before-export", action="store_true")
    check.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.cmd == "database":
        package(args.name, args.directory, args.assets)
        return
    expected = manifest(databases=not args.before_export)
    if args.hosted:
        assets, draft = hosted()
        compare(expected, assets)
        print("Hosted archives agree", "draft" if draft else "published", flush=True)
    report = verify(expected, args.local)
    if args.out:
        write(args.out, report)
    print(report["count"], report["size"], flush=True)


if __name__ == "__main__":
    main()
