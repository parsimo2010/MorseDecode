"""Rebuild selected receiver audio directly from the original samples and frozen tuning rows."""

import argparse
import hashlib
import json
import re
import tempfile
import wave
from collections import defaultdict
from pathlib import Path

import find_cw as radio
import pyarrow.parquet as pq


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def member(base, name):
    p = (base / name).resolve()
    require(p.is_relative_to(base.resolve()), "Unsafe path")
    return p


def registry(base):
    return json.loads((base / "manifests/recordings.json").read_bytes())


def master(base, src, work, copy=False):
    """Use a checked flat recording directly, or join its parts in order."""
    out = member(work, src["file"])
    if out.exists():
        require(digest(out) == src["sha256"], "Conflicting master " + str(out))
        return out
    pieces = src["parts"]
    if not copy and len(pieces) == 1:
        p = member(base, pieces[0]["path"])
        require(digest(p) == src["sha256"], "Bad recording " + str(p))
        return p
    h = hashlib.sha256()
    tmp = out.with_name(out.name + ".partial")
    with tmp.open("xb") as dest:
        for info in pieces:
            p = member(base, info["path"])
            require(dest.tell() == info["offset"] and p.stat().st_size == info["size"], str(p))
            part = hashlib.sha256()
            with p.open("rb") as f:
                while block := f.read(4 << 20):
                    part.update(block)
                    h.update(block)
                    dest.write(block)
            require(part.hexdigest() == info["sha256"], "Damaged part " + str(p))
    require(h.hexdigest() == src["sha256"], "Mismatched recording")
    tmp.rename(out)
    return out


def emit(dest, key, pcm):
    require(re.fullmatch(r"[a-zA-Z0-9_.-]+", key), "Unsafe identifier")
    dest.mkdir(parents=True, exist_ok=True)
    p = member(dest, key + ".wav")
    if p.exists():
        with wave.open(str(p), "rb") as f:
            require(
                (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 8000)
                and f.readframes(f.getnframes()) == pcm,
                "Different existing WAV " + str(p),
            )
    else:
        radio.dsp.save_wave(p, pcm)


def render(base, src, recipes, out, *, excerpt=None, verify=False, cache=None):
    radio.check_registry(src)
    groups = defaultdict(list)
    for r in recipes:
        require(r["source_id"] == src["source_id"], "Recipe refers to another source")
        groups[r["stream"], r["slice_center_hz"], r["start_48k"], r["end_48k"]].append(r)
    require(groups, "No matching recipes")
    count = 0
    with tempfile.TemporaryDirectory(dir=out) as td:
        work = cache or Path(td)
        work.mkdir(exist_ok=True, parents=True)
        path = master(base, src, work)
        radio.prepare(path, src, work)
        for key, items in sorted(groups.items()):
            x = radio.channelized(path, src, work, *key)
            spectrum, n = radio.dsp.fft_block(x)
            for r in items:
                require(
                    n == r["fft_seconds"] and len(x) // 6 == r["frames"], "Wrong receiver clock"
                )
                pcm, _ = radio.dsp.render(
                    spectrum, n, r["receiver_bin"], r["frames"], r["filter_hz"]
                )
                uid = r["window_id"]
                require(
                    hashlib.sha256(b"8000/2/" + pcm).hexdigest() == uid,
                    "PCM mismatch, check library versions and FFT platform for " + uid,
                )
                if excerpt is not None:
                    a, b = excerpt["start"], excerpt["end"]
                    data = pcm[2 * a : 2 * b]
                    require(
                        hashlib.sha256(data).hexdigest() == excerpt["pcm_sha256"], "Clip mismatch"
                    )
                    if not verify:
                        emit(out / "clips", excerpt["clip_id"], data)
                if not verify and (excerpt is None or "recipe" in excerpt):
                    emit(out / "windows" / r["pack"] / uid[:2], uid, pcm)
                count += 1
    return count


def rows(root, table, filters, columns):
    for path in sorted((root / table).glob("*/*.parquet")):
        t = pq.read_table(path, columns=columns, filters=filters, use_threads=False)
        for batch in t.to_batches(max_chunksize=2048):
            yield from batch.to_pylist()


def run(args):
    base = args.root.resolve()
    out = args.out.resolve()
    require(not out.is_relative_to(base), "Select output outside the dataset")
    out.mkdir(parents=True, exist_ok=True)
    records = registry(base)["recordings"]
    if args.samples:
        examples = json.loads((base / "manifests/examples.json").read_bytes())
        for e in examples:
            src = next(r for r in records if r["source_id"] == e["source_id"])
            if src["rate"] > 48000 and not args.wide:
                continue
            render(base, src, [e["recipe"]], out, excerpt=e, verify=args.verify_only)
            print("Exact window and clip", e["recording"], e["clip_id"], flush=True)
        return
    if args.clip:
        cols = [
            "source_id",
            "window_id",
            "clip_id",
            "pack",
            "start_frame",
            "end_frame",
            "pcm_sha256",
            "wav_bytes",
        ]
        (c,) = rows(base, "clips", [("clip_id", "=", args.clip)], cols)
        if not c["window_id"]:
            import io

            with wave.open(io.BytesIO(c["wav_bytes"]), "rb") as f:
                pcm = f.readframes(f.getnframes())
            require(hashlib.sha256(pcm).hexdigest() == c["pcm_sha256"], "Legacy PCM mismatch")
            if not args.verify_only:
                emit(out / "clips", c["clip_id"], pcm)
            print("Extracted stored legacy clip", args.clip)
            return
        excerpt = dict(c, start=c["start_frame"], end=c["end_frame"])
    else:
        excerpt = None
    sources = [
        r
        for r in records
        if args.all
        or args.source in (r["file"], r["source_id"])
        or (excerpt and r["source_id"] == excerpt["source_id"])
    ]
    require(sources, "Choose an exact name from manifests/recordings.json")
    for src in sources:
        if args.master:
            print(master(base, src, out, copy=True))
            continue
        fil = [("source_id", "=", src["source_id"])]
        if excerpt:
            fil.extend([("window_id", "=", excerpt["window_id"]), ("pack", "=", excerpt["pack"])])
        if args.window:
            fil.append(("window_id", "=", args.window))
        if args.split:
            fil.append(("split", "=", args.split))
        cols = "pack source_id window_id stream slice_center_hz start_48k end_48k receiver_bin fft_seconds frames filter_hz".split()
        recipes = rows(base, "windows", fil, cols)
        first = next(recipes, None)
        if first is None and args.all:
            continue
        require(first, "No matching recipes")
        import itertools

        n = render(
            base,
            src,
            itertools.chain([first], recipes),
            out,
            excerpt=excerpt,
            verify=args.verify_only,
            cache=out / "cache" if args.keep_cache else None,
        )
        print(src["file"], n, "windows verified", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path, help="Separate output directory")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument(
        "--samples", action="store_true", help="Test short examples using the embedded recipes"
    )
    g.add_argument("--source", help="Recording name or SHA-256")
    g.add_argument(
        "--all", action="store_true", help="All candidate windows, potentially over a TB"
    )
    g.add_argument("--clip", help="Recreate one benchmark excerpt by ID")
    p.add_argument("--wide", action="store_true", help="Include the larger I/Q sample test")
    p.add_argument("--master", action="store_true", help="Join original recording parts only")
    p.add_argument("--window", help="One window ID from the selected source")
    p.add_argument("--split", choices=["train", "valid", "test", "guard", "original_holdout"])
    p.add_argument("--verify-only", action="store_true", help="Verify generated audio in memory")
    p.add_argument(
        "--keep-cache", action="store_true", help="Reuse joined masters and channelized slices"
    )
    a = p.parse_args()
    if a.master and (not a.source or a.window or a.split or a.verify_only):
        p.error("Use --master with --source only")
    if a.window and not a.source:
        p.error("--window requires --source")
    if a.split and not (a.all or a.source):
        p.error("--split requires --source or --all")
    if a.wide and not a.samples:
        p.error("--wide requires --samples")
    run(a)
