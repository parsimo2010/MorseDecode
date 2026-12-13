"""Write a small verified distribution using the source checksums from the original export."""

import argparse
import json
import shutil
import sqlite3
import urllib.parse
from pathlib import Path

from verify_compact import audit, digest, need

HERE = Path(__file__).resolve().parent


def seal(root):
    def read(name):
        return json.loads((root / "manifests" / (name + ".json")).read_bytes())

    def size(part):
        path = root / part
        n = (
            path.stat().st_size
            if path.is_file()
            else sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
        )
        return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"

    for name in ("rebuild.py", "verify_compact.py", "index_clips.py"):
        shutil.copyfile(HERE / name, root / "tools" / name)
    for name in ("LICENSE.md", "requirements.txt"):
        shutil.copyfile(HERE / name, root / name)
    cov = read("coverage")
    reg = read("recordings")
    sources = {s["source_id"]: s for s in reg["recordings"]}
    examples = read("examples")
    ex = next(e for e in examples if e["recording"].startswith("HDSDR"))
    db = sqlite3.connect((root / "annotations.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
    cov["mark_count"] = db.execute("SELECT count(*) FROM marks").fetchone()[0]
    samples = [
        "# Exact reconstruction examples",
        "",
        "These keyed excerpts are already in the benchmark. The short self-test uses the first three recordings. The optional wideband test adds the last. The sample files total about two megabytes. All WAVs use an 8 kHz clock.",
        "",
        "| Source part | Rendered window | Labelled clip | Transcript | License |",
        "|---|---|---|---|---|",
    ]
    for e in examples:
        name = e["recording"]
        part = sources[e["source_id"]]["parts"][0]["path"]
        item = db.execute(
            "SELECT text,pcm_sha256 FROM clips WHERE clip_id=? AND verified=1", (e["clip_id"],)
        ).fetchone()
        need(item and item[1] == e["pcm_sha256"], "Sample reference mismatch")
        samples.append(
            f"| [{name}]({urllib.parse.quote(part)}) | [WAV](samples/{e['window_id']}.wav) | [{e['clip_id']}](samples/{e['clip_id']}.wav) | {item[0].replace('|', '&#124;')} | {e['license_id']} |"
        )
    db.close()
    (root / "SAMPLES.md").write_bytes(("\n".join(samples) + "\n").encode())
    (root / "manifests/coverage.json").write_bytes((json.dumps(cov, indent=2) + "\n").encode())
    splits = ["train", "validation", "test", "guard", "original_holdout"]
    table = [
        "| Partition | All clips | Accepted | Window recipes | Timed receiver cases |",
        "|---|---:|---:|---:|---:|",
    ]
    for split in splits:
        table.append(
            "| "
            + split
            + " | "
            + " | ".join(
                f"{cov[k].get(split, 0):,}" for k in ("clips", "verified", "windows", "sessions")
            )
            + " |"
        )
    attr = [
        "* -text",
        "*.parquet filter=lfs diff=lfs merge=lfs -text",
        "*.sqlite filter=lfs diff=lfs merge=lfs -text",
    ]
    attr += [
        p + "/** filter=lfs diff=lfs merge=lfs -text" for p in ("originals", "downloads", "samples")
    ]
    (root / ".gitattributes").write_bytes(("\n".join(attr) + "\n").encode())
    config = [
        "---",
        "pretty_name: Off-air CW signal dataset with timed Morse references",
        "license: other",
        "license_name: mixed-cw-sources",
        "license_link: LICENSE.md",
        "tags: [audio, morse-code, cw, amateur-radio]",
        "configs:",
    ]
    for kind in ("clips", "windows", "sessions"):
        config.append("- config_name: " + kind)
        if kind == "clips":
            config.append("  default: true")
        config.append("  data_files:")
        for split in splits:
            if cov[kind].get(split):
                config.extend(["  - split: " + split, f'    path: "{kind}/{split}/*.parquet"'])
    card = "\n".join(config + ["---", ""]) + "\n" + (HERE / "CARD.md").read_text(encoding="utf-8")
    verified = sum(cov["verified"].values())
    values = dict(
        sources=len(sources),
        verified=verified,
        held=sum(cov["clips"].values()) - verified,
        windows=sum(cov["windows"].values()),
        marks=cov["mark_count"],
        guides=sum(cov["marks"].values()),
        sessions=sum(cov["sessions"].values()),
        dbsize=size("annotations.sqlite"),
        rawsize=size("originals"),
        clipsize=size("clips"),
        trainsize=size("clips/train"),
        windowsize=size("windows"),
        wavsize=f"{sum(cov['samples_8khz'].values()) * 2 / 1e12:.2f} TB",
        example=ex["clip_id"],
        recording=ex["recording"],
        window=ex["window_id"],
        split_table="\n".join(table),
    )
    for k, v in values.items():
        card = card.replace("@" + k + "@", f"{v:,}" if isinstance(v, int) else v)
    need("@" not in card, "Unresolved dataset card key")
    (root / "README.md").write_bytes(card.encode())
    frozen = {
        p["path"]: p["sha256"] for r in reg["recordings"] + reg["derived"] for p in r["parts"]
    }
    frozen.update({d["path"]: d["sha256"] for d in read("downloads")})
    manifest = []
    for f in sorted(root.rglob("*")):
        if f.is_file() and f.name != "SHA256SUMS":
            name = f.relative_to(root).as_posix()
            need("__pycache__" not in name and not f.is_symlink(), name)
            manifest.append((frozen.get(name) or digest(f)) + "  " + name)
    (root / "SHA256SUMS").write_bytes(("\n".join(manifest) + "\n").encode())
    audit(root)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("samples", type=Path)
    args = p.parse_args()
    dest = args.root / "samples"
    dest.mkdir(exist_ok=True)
    for e in json.loads((args.root / "manifests/examples.json").read_bytes()):
        for key in ("clip_id", "window_id"):
            name = e[key] + ".wav"
            (f,) = args.samples.rglob(name)
            shutil.copyfile(f, dest / name)
    seal(args.root)
