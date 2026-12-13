"""Project the sealed survey onto authorized sources, ready for selective downloads."""

import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import wave
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

LOCK = "d2a8c7158067c4985168c49e6472d777c5c65d5fc988f315eb493a2a65582045"
OWNER = "owner-authorized"
CC0 = "CC0-1.0"
BY = "CC-BY-4.0"
MORE = {
    "forty": (CC0, "Buss1000, Lots of Morse Code, Quincy, 2013"),
    "kc2lrc-20170821": (BY, "Sam Rose, KC2LRC (FN13wa) 20M CW Wideband I/Q Recording, 2017"),
}
HERE = Path(__file__).resolve().parent
MEASURES = "dit_ms dit_mark_ms dah_mark_ms element_gap_ms letter_gap_ms word_gap_ms element_jitter_pct dah_dit_ratio".split()


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    )


def sums(src):
    p = src / "SHA256SUMS"
    check(sha(p) == LOCK, "Unexpected survey revision")
    return {r[66:]: r[:64] for r in p.read_text().splitlines()}


def stage(a):
    src, out = a.full, a.dest
    saved = sums(src)
    out.mkdir(exist_ok=False)

    def link(rel, code, size):
        f, dest = src / rel, out / rel
        check(saved[rel] == code and f.stat().st_size == size and not f.is_symlink(), rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.link(f, dest)
        check(f.samefile(dest), rel)

    def add(f, rel, code):
        check(sha(f) == code, str(f))
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, target)
        check(sha(target) == code, rel)
        return {"path": rel, "sha256": code, "size": f.stat().st_size, "offset": 0}

    def ledger(name):
        p = "manifests/" + name + ".json"
        check(sha(src / p) == saved[p], p)
        return read(src / p)

    registry = ledger("recordings")
    keep, exclusions = [], []
    downloads = ledger("downloads")
    for d in downloads:
        link(d["path"], d["sha256"], d["bytes"])
    for r in registry["recordings"]:
        name = r["file"]
        if r["distributed"]:
            if r["group"] == "public":
                check(r["rights"] == CC0, name)
                r["credit"] = r["upstream"]["source"]
            else:
                check(
                    name.lower().startswith(("gqrx_", "hdsdr_", "websdr_recording_", "noise_")),
                    name,
                )
                r["rights"] = OWNER
                r["credit"] = "parsimo2010"
            for p in r["parts"]:
                link(p["path"], p["sha256"], p["size"])
        elif r.get("event") in MORE:
            rights, credit = MORE[r["event"]]
            r.update(distributed=True, rights=rights, credit=credit)
            f = a.material / "external-pcm" / name
            rel = "originals/" + r["source_id"][:12] + "/" + name
            r["parts"] = [add(f, rel, r["source_id"])]
            orig = a.cw / r.pop("original_path")
            if r["event"] == "forty":
                p = add(orig, "downloads/204968_3560882-hq.mp3", r["original_sha256"])
                downloads.append(
                    dict(
                        path=p["path"],
                        source_id=r["source_id"],
                        bytes=p["size"],
                        rights=CC0,
                        sha256=p["sha256"],
                        url=r["upstream"]["url"],
                    )
                )
        else:
            u = r["upstream"]
            exclusions.append(
                [
                    r["family"],
                    u.get("filename") or u.get("member") or Path(r["original_path"]).name,
                    r["event"],
                    r["original_sha256"],
                    u.get("page") or u.get("provenance") or u["url"],
                    u["url"],
                    "No documented permission for redistribution in source inventory",
                ]
            )
            continue
        keep.append(r)
    for r in registry["derived"]:
        check(r["rights"] == CC0, r["file"])
        for p in r["parts"]:
            link(p["path"], p["sha256"], p["size"])
    check(
        len(keep) == len({r["source_id"] for r in keep}) == 59 and len(exclusions) == 39,
        "Wrong authorized inventory",
    )
    check(Counter(r["rights"] for r in keep) == {OWNER: 54, CC0: 4, BY: 1}, "Check licenses")
    check(sum(x[0] == "conversations" for x in exclusions) == 24, "Drive exclusions")
    with (out.parent / (out.name + "-excluded.csv")).open(
        "x", newline="", encoding="utf-8-sig"
    ) as fp:
        w = csv.writer(fp)
        w.writerow(["family", "filename", "event", "sha256", "source_page", "download", "reason"])
        w.writerows(exclusions)
    write(out / "manifests/recordings.json", dict(recordings=keep, derived=registry["derived"]))
    write(out / "manifests/downloads.json", downloads)
    for name in ("find_cw.py", "cw_search.py", "prepare_public_audio.py", "CWformer-LICENSE"):
        rel = "tools/" + name
        add(src / rel, rel, saved[rel])
    print("Sources", len(keep), "excluded", len(exclusions), flush=True)


def export(a):
    src, out = a.full, a.dest
    saved = sums(src)
    reg = read(out / "manifests/recordings.json")["recordings"]
    names = {r["source_id"]: r["file"] for r in reg}
    licenses = {r["source_id"]: r["rights"] for r in reg}
    eligible = pa.array(list(names))
    seen = set()
    linked = {}
    coverage = defaultdict(Counter)
    summary = defaultdict(Counter)
    samples = {}
    refs = {}
    sample_sources = {}
    for kind in ("clips", "windows", "sessions"):
        for f in sorted((src / kind).glob("*/*.parquet")):
            rel = f.relative_to(src)
            check(sha(f) == saved[rel.as_posix()], str(f))
            pf = pq.ParquetFile(f)
            split = rel.parts[1]
            columns = [
                c
                for c in pf.schema_arrow.names
                if c not in {"audio_index", "audio_part", "distributed", "attempt_a", "attempt_b"}
            ]
            if kind == "sessions":
                columns = [c for c in columns if c not in {"path", "wav_bytes"}]
            writer = None
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            for batch in pf.iter_batches(
                batch_size=8192 if kind == "windows" else 256, columns=columns
            ):
                b = batch.filter(pc.is_in(batch.column("source_id"), value_set=eligible))
                if not len(b):
                    continue
                ids = b.column("source_id").to_pylist()
                data = (
                    pa.Table.from_batches([b])
                    .append_column("recording", pa.array([names[i] for i in ids]))
                    .append_column("license_id", pa.array([licenses[i] for i in ids]))
                )
                summary[kind].update(ids)
                coverage[kind][split] += len(b)
                if kind == "clips":
                    metrics = {k: [] for k in MEASURES}
                    wavs = []
                    for c in b.to_pylist():
                        key = c["clip_id"]
                        check(key not in seen and c["verified"] == bool(c["text"]), key)
                        seen.add(key)
                        wavdata = c["wav_bytes"]
                        if not wavdata:
                            check(
                                Path(key).name == key and licenses[c["source_id"]] in (CC0, BY), key
                            )
                            wavdata = (HERE.parents[1] / "audio" / (key + ".wav")).read_bytes()
                        with wave.open(io.BytesIO(wavdata)) as w:
                            check(
                                w.getnchannels() == 1
                                and w.getsampwidth() == 2
                                and w.getframerate() == 8000
                                and w.getnframes() == c["end_frame"] - c["start_frame"]
                                and hashlib.sha256(w.readframes(w.getnframes())).hexdigest()
                                == c["pcm_sha256"],
                                key,
                            )
                        wavs.append(wavdata)
                        m = json.loads(c["measurements_json"] or "{}")
                        for k in metrics:
                            metrics[k].append(m.get(k))
                        coverage["clip_status"][c["status"]] += 1
                        if c["verified"]:
                            coverage["verified"][split] += 1
                        if c["guide_json"]:
                            coverage["marks"][split] += 1
                        if c["window_id"]:
                            linked[key] = (
                                c["source_id"],
                                c["pack"],
                                c["window_id"],
                                c["verified"],
                                c["split"],
                            )
                            if c["verified"] and c["source_id"] not in sample_sources:
                                sample_sources[c["source_id"]] = key
                                refs[key] = dict(
                                    clip_id=key,
                                    window_id=c["window_id"],
                                    pack=c["pack"],
                                    recording=names[c["source_id"]],
                                    source_id=c["source_id"],
                                    start=c["start_frame"],
                                    end=c["end_frame"],
                                    pcm_sha256=c["pcm_sha256"],
                                    license_id=licenses[c["source_id"]],
                                )
                    data = data.set_column(
                        data.schema.get_field_index("wav_bytes"),
                        "wav_bytes",
                        pa.array(wavs, type=pa.binary()),
                    )
                    for k, v in metrics.items():
                        data = data.append_column(k, pa.array(v, type=pa.float64()))
                elif kind == "windows":
                    for key in ("verified_clips", "withheld_clips"):
                        ids_list = data[key].to_pylist()
                        for j, items in enumerate(ids_list):
                            for cid in items or []:
                                expected = (
                                    ids[j],
                                    data["pack"][j].as_py(),
                                    data["window_id"][j].as_py(),
                                    key == "verified_clips",
                                    data["split"][j].as_py(),
                                )
                                check(linked.pop(cid) == expected, cid)
                                if cid in refs:
                                    recipe = data.slice(j, 1).to_pylist()[0]
                                    samples[names[ids[j]]] = dict(**refs[cid], recipe=recipe)
                    coverage["window_status"].update(data["status"].to_pylist())
                    coverage["samples_8khz"][split] += pc.sum(data["frames"]).as_py()
                if writer is None:
                    writer = pq.ParquetWriter(
                        dest, data.schema, compression="zstd", compression_level=2
                    )
                writer.write_table(data)
            if writer:
                writer.close()
        print(kind, dict(coverage[kind]), flush=True)
    check(
        not linked and len(seen) == 135670 and set(summary["windows"]) <= set(names),
        ("Mismatch", len(linked), len(seen), len(summary["windows"])),
    )
    write(out / "manifests/coverage.json", dict(coverage))
    write(out / "manifests/counts_by_source.json", dict(summary))
    short = sorted(reg, key=lambda r: r["bytes"])
    choose = {}
    for r in short:
        if r["file"] not in samples:
            continue
        family = r["file"].split("_")[0].lower()
        if family in ("hdsdr", "gqrx", "websdr") and r["rate"] == 48000:
            choose.setdefault(family, samples[r["file"]])
        if r["group"] == "public":
            choose.setdefault("cc0", samples[r["file"]])
        if r.get("event") == "kc2lrc-20170821":
            choose["iq"] = samples[r["file"]]
    write(out / "manifests/examples.json", list(choose.values()))
    print("Samples", list(choose), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("full", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("cw", type=Path)
    p.add_argument("material", type=Path)
    args = p.parse_args()
    stage(args)
    export(args)
