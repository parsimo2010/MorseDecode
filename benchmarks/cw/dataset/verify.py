"""Independently cross-check a staged CW corpus or verify a downloaded copy.

Use --metadata to check joins and ledgers without reading large binary assets.
The default verifies file digests and sample objects. --decode-all reads every
stored waveform and verifies its PCM against the blinded identifier or reference.
"""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq
from read_cw import decode, inside, read_wav

TABLES = ("clips", "windows", "history", "receivers", "sessions", "auxiliary")
SPLITS = {
    "valid": "validation",
    "guard": "guard",
    "test": "test",
    "train": "train",
    "original_holdout": "original_holdout",
}


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def scheduled(s, a, b, split):
    rate = s["rate"]
    return any(
        name == split and first / rate - 0.001 <= a < b <= stop / rate + 0.001
        for first, stop, name in s["partition"]
    )


def inputs(root, full):
    sources = read(root / "manifests/recordings.json")
    data = sources["recordings"]
    lookup = {s["source_id"]: s for s in data}
    ensure(len(lookup) == len(data) == 98, "Expected 98 independent recordings")
    ensure(sum(bool(r["distributed"]) for r in data) == 57, "Wrong number of local masters")
    ensure(len(sources["derived"]) == 1, "Missing QRN version")
    upstream = read(root / "manifests/reconstruction.json")
    raw = set()
    for r in data + sources["derived"]:
        if "partition" in r:
            ensure(r["source_id"] == r["sha256"], "Source ID mismatch")
            start = 0
            for a, b, label in r["partition"]:
                ensure(a == start and b > a and label in SPLITS, "Invalid partition")
                start = b
            ensure(start == r["frames"], "Incomplete timeline")
        if r.get("group") == "external":
            u = upstream[r["event"]]
            ensure(
                not r["parts"]
                and not r["distributed"]
                and r["upstream"]["url"].startswith(("https://", "http://")),
                "Provider audio or missing URL",
            )
            ensure(
                u["master"] == r["source_id"] and u["provider"] == r["upstream"],
                "Wrong provider hash",
            )
            ensure(
                r["upstream"].get("playback_sha256", r["upstream"]["sha256"])
                == r["original_sha256"],
                "Playback mismatch",
            )
            continue
        offset = 0
        h = hashlib.sha256()
        for part in r["parts"]:
            path = inside(root, part["path"])
            raw.add(part["path"])
            ensure(
                path.stat().st_size == part["size"] and part["offset"] == offset,
                "Incomplete original",
            )
            offset += part["size"]
            if full:
                hp = hashlib.sha256()
                with path.open("rb") as stream:
                    for buf in iter(lambda: stream.read(8 << 20), b""):
                        h.update(buf)
                        hp.update(buf)
                ensure(hp.hexdigest() == part["sha256"], "Original part mismatch")
        ensure(
            offset == r["bytes"] and (not full or h.hexdigest() == r["sha256"]),
            "Incorrect reassembled original",
        )
    ensure(
        len(upstream) == 41 and sum(r["views"] for r in upstream.values()) == 343,
        "Incomplete reconstruction checks",
    )
    ensure(raw == names(root, "originals"), "Unexpected original files")
    downloads = read(root / "manifests/downloads.json")
    ensure(
        len(downloads) == 3 and {r["path"] for r in downloads} == names(root, "downloads"),
        "Missing public download",
    )
    for r in downloads:
        ensure(
            sha(inside(root, r["path"])) == r["sha256"]
            and lookup[r["source_id"]]["group"] == "public",
            "Altered public source",
        )
    return lookup


def names(root, folder):
    return {p.relative_to(root).as_posix() for p in (root / folder).rglob("*") if p.is_file()}


def check_evidence(root, full):
    info = root / "manifests"
    proof = read(info / "evidence.json")["files"]
    attempts = read(info / "observations.json")
    ensure(set(proof) == names(root, "evidence"), "Unexpected evidence")
    ensure(
        set(attempts) == {p for p in names(root, "observations") if p.endswith(".gz")},
        "Incomplete blind observations",
    )
    for file, code in {**attempts, **proof}.items():
        p = inside(root, file)
        if full or p.stat().st_size < 2_000_000:
            ensure(sha(p) == code, "Altered evidence " + file)
    review = root / "evidence/MorseDecode/review/dec12"
    verified = set()
    counts = Counter()
    for path in review.glob("*-read-lock.json"):
        lock = read(path)
        readers = lock.get("readers", "ab")
        if len(readers) != 2:
            continue
        pack = lock["survey"]
        for side, h in zip(readers, lock["passes"], strict=True):
            rel = f"observations/{pack}/{side}.jsonl.gz"
            ensure(attempts.get(rel) == h, "Missing reader " + rel)
            counts[pack] += 1
            verified.add(rel)
        if lock.get("controls"):
            excluded = read(root / "observations" / pack / "exclude_controls.json")
            ensure(len(excluded) == len(set(excluded)) == lock["controls"], "Missing control IDs")
    ensure(verified == set(attempts) and len(counts) == 15, "Wrong survey count")
    return dict(counts)


def tables(root, decode_all, full):
    p = root / "manifests"
    clipdata = read(p / "clips.json")
    sessions = read(p / "sessions.json")
    history = {f.stem: read(f) for f in sorted(p.glob("history-*.json"))}
    ensure(
        set(history)
        == {"history-" + k for k in ("nov29", "channels", "dec05", "dec06", "retired", "targeted")},
        "Missing historical review",
    )
    groups = dict(
        clips=list(clipdata.values()),
        history=list(history.values()),
        windows=[read(p / "windows.json")],
        receivers=[v["windows"] for v in sessions.values()],
        sessions=[v["cases"] for v in sessions.values()],
        auxiliary=[read(p / "auxiliary.json"), read(p / "auxiliary-audit.json")],
    )
    counts = {}
    for table, plans in groups.items():
        tot = Counter()
        assets = {}
        for plan in plans:
            tot.update(plan["counts"])
            for a in plan["assets"]:
                ensure(a["path"] not in assets, "Repeated table part")
                assets[a["path"]] = a
        observed = Counter()
        ensure(set(assets) == names(root, table), "Unmanifested table part " + table)
        schema = None
        for f, entry in assets.items():
            path = inside(root, f)
            ensure(path.stat().st_size == entry["bytes"], "Changed table size " + f)
            if full:
                ensure(sha(path) == entry["sha256"], "Bad table hash " + f)
            t = pq.ParquetFile(path)
            if schema is None:
                schema = t.schema_arrow
            ensure(
                t.schema_arrow == schema and t.metadata.num_rows == entry["rows"],
                "Changed schema or count " + f,
            )
            observed[path.parent.name] += entry["rows"]
        ensure({SPLITS[k]: n for k, n in tot.items()} == observed, "Wrong split totals in " + table)
        counts[table] = dict(observed)
    ensure(
        sum(counts["history"].values()) == sum((10476, 289, 9152, 2446, 7305, 135)),
        "Incomplete history",
    )
    ensure(sum(counts["sessions"].values()) == 14251, "Wrong session count")
    ensure(sum(counts["auxiliary"].values()) == 6505, "Wrong auxiliary count")
    return counts


def stream(root, table, columns, decode_all=False):
    for p in sorted((root / table).glob("*/*.parquet")):
        t = pq.ParquetFile(p)
        keys = list(columns)
        if decode_all:
            keys += sorted(
                set(t.schema_arrow.names).intersection(
                    {
                        "rate",
                        "sample_rate",
                        "frames",
                        "start_frame",
                        "end_frame",
                        "sha256",
                        "pcm_sha256",
                        "wav_bytes",
                    }
                )
                - set(keys)
            )
        ensure(set(keys) <= set(t.schema_arrow.names), "Missing columns")
        if "wav_bytes" in t.schema_arrow.names:
            for j in range(t.metadata.num_row_groups):
                # Use schema paths for nested columns before wav_bytes.
                g = t.metadata.row_group(j)
                w = next(
                    g.column(i)
                    for i in range(g.num_columns)
                    if g.column(i).path_in_schema == "wav_bytes"
                )
                values = t.read_row_group(j, columns=["distributed"]).column(0).to_pylist()
                ensure(
                    w.statistics is not None and (w.statistics.null_count == values.count(False)),
                    "Unexpected missing or hosted audio in " + str(p),
                )
        for batch in t.iter_batches(
            batch_size=256 if decode_all else 4096, columns=keys, use_threads=False
        ):
            for r in batch.to_pylist():
                ensure(SPLITS[r["split"]] == p.parent.name, "Split label mismatch")
                if decode_all:
                    if r["distributed"]:
                        read_wav(r)
                    else:
                        ensure(r["wav_bytes"] is None, "Undeclared provider waveform")
                yield r


def source_of(row, lookup):
    src = lookup[row["source_id"]]
    ensure(
        bool(src["distributed"]) == row["distributed"],
        "External audio leaked or local audio missing",
    )
    ensure(
        scheduled(src, row["start_s"], row["end_s"], row["split"]),
        f"Off timeline {src['source_id'][:12]} {row['start_s']} {row['end_s']} {row['split']}",
    )
    return src


def check_clips(root, lookup, decode_all):
    ledger = read(root / "manifests/withhold.json")["clips"]
    rejected = {v["id"]: v for v in ledger}
    ensure(len(rejected) == len(ledger), "Duplicate dispute")
    catalogue = read(root / "manifests/expanded-sources.json")["parts"]
    parts = Counter()
    clips = {}
    refs = Counter()
    fields = "clip_id part source_id split start_s end_s verified text proposed_text status distributed pcm_sha256 pack window_id usage".split()
    for r in stream(root, "clips", fields, decode_all):
        source_of(r, lookup)
        ident = r["clip_id"]
        ensure(ident not in clips, "Duplicate clip " + ident)
        parts[r["part"]] += 1
        decision = rejected.pop(ident, None)
        if decision:
            for k, j in (
                ("status", "decision"),
                ("part", "part"),
                ("pcm_sha256", "pcm_sha256"),
                ("proposed_text", "text"),
            ):
                ensure(r[k] == decision[j], "Withhold mismatch " + ident)
            ensure(not r["verified"], "Withheld clip labeled")
        else:
            ensure(r["verified"] and not r["proposed_text"], "Missing or conflicting clip label")
        ensure(bool(r["text"] and r["text"].strip()) == r["verified"], "Incorrect verified text")
        if r["part"] != "original":
            ensure(r["window_id"] and r["pack"], "Missing blind review link")
        refs[r["status"]] += 1
        clips[ident] = tuple(
            r[k]
            for k in ("source_id", "split", "pack", "window_id", "verified", "start_s", "end_s")
        )
    expected = {
        (
            "original"
            if c["format"] == "json"
            else Path(c["path"]).name.removesuffix("-catalog.jsonl.gz")
        ): c["clips"]
        for c in catalogue
    }
    ensure(not rejected and expected == parts, "Incomplete clip catalogue")
    return clips, dict(refs)


def check_receivers(root, lookup, decode_all):
    cases = {}
    cols = "source_id split corpus window_id start_s end_s distributed".split()
    for r in stream(root, "sessions", cols + ["case_id", "text", "verified"], decode_all):
        source_of(r, lookup)
        ensure(bool(r["text"] and r["text"].strip()) == r["verified"], "Empty verified case")
        k = r["corpus"], r["case_id"]
        ensure(k not in cases, "Duplicate receiver case")
        cases[k] = r
    seen = set()
    mapped = set()
    for r in stream(root, "receivers", cols + ["case_ids", "view"], decode_all):
        source_of(r, lookup)
        key = r["corpus"], r["window_id"], r["view"]
        ensure(key not in seen, "Duplicate receiver view")
        seen.add(key)
        for ident in r["case_ids"]:
            k = r["corpus"], ident
            c = cases[k]
            ensure(
                all(c[v] == r[v] for v in ("window_id", "source_id", "split")),
                "Case/receiver mismatch",
            )
            ensure(
                r["start_s"] - 0.001 <= c["start_s"] < c["end_s"] <= r["end_s"] + 0.001,
                "Case exceeds window",
            )
            mapped.add(k)
    ensure(mapped == cases.keys(), "Orphaned receiver case")
    return Counter(
        verified=sum(c["verified"] for c in cases.values()), cases=len(cases), views=len(seen)
    )


def check_other(root, lookup, clips, decode_all):
    historical = set()
    fields = "part trial_id source_id split start_s end_s verified_clips distributed".split()
    for r in stream(root, "history", fields, decode_all):
        source_of(r, lookup)
        ident = r["part"], r["trial_id"]
        ensure(ident not in historical, "Duplicate historical clip " + str(ident))
        historical.add(ident)
        for c in r["verified_clips"]:
            ensure(clips[c][:2] == (r["source_id"], r["split"]), "Bad historical review link")
    items = set()
    for r in stream(
        root,
        "auxiliary",
        "group item_id source_id source_ids split distributed verified text".split(),
        decode_all,
    ):
        key = r["group"], r["item_id"]
        ensure(key not in items, "Duplicate auxiliary clip " + str(key))
        items.add(key)
        ensure(bool(r["text"] and r["text"].strip()) == r["verified"], "Empty auxiliary target")
        owners = list(r["source_ids"] or []) + ([r["source_id"]] if r["source_id"] else [])
        ensure(
            all(lookup[c]["distributed"] for c in owners) == r["distributed"],
            "Wrong audio distribution",
        )
    return len(historical), len(items)


def check_windows(root, lookup, clips):
    plans = read(root / "manifests/windows.json")["packs"]
    linked = {k: v for k, v in clips.items() if v[2]}
    states = defaultdict(Counter)
    identifiers = defaultdict(dict)
    columns = "pack window_id start_s end_s source_id split frames distributed verified_clips withheld_clips status audio_part audio_index".split()
    for r in stream(root, "windows", columns):
        source_of(r, lookup)
        pack = r["pack"]
        ident = r["window_id"]
        ensure(ident not in identifiers[pack], "Repeated blind ID in " + pack)
        states[pack][r["status"]] += 1
        if r["distributed"]:
            path = r["audio_part"]
            ensure(
                path.startswith("window_audio/" + pack + "/")
                and r["audio_index"]
                == path.replace("window_audio/", "window_index/").replace(".bin", ".parquet"),
                "Wrong audio locator",
            )
            identifiers[pack][ident] = (int(Path(path).stem), r["frames"])
        else:
            ensure(r["audio_part"] is None and r["audio_index"] is None, "Provider audio in blob")
            identifiers[pack][ident] = None
        for positive, refs in [(True, r["verified_clips"]), (False, r["withheld_clips"])]:
            for ref in refs:
                src, split, kind, code, accepted, a, b = linked.pop(ref)
                ensure(
                    (src, split, kind, code, accepted)
                    == (r["source_id"], r["split"], pack, ident, positive),
                    "Incorrect window linkage " + ref,
                )
                ensure(
                    r["start_s"] - 0.001 <= a < b <= r["end_s"] + 0.001,
                    "Clip exceeds window " + ref,
                )
    ensure(not linked and plans.keys() == states.keys(), "Missing blind window or reference")
    for name, plan in plans.items():
        ensure(
            len(identifiers[name]) == plan["unique"] == plan["occurrences"]
            and states[name] == plan["states"],
            "Wrong window totals",
        )
    ensure(sum(map(len, identifiers.values())) == 3016241, "Incomplete window set")
    return identifiers


def check_blob(root, entry, full, decode_all):
    path = inside(root, entry["path"])
    index = inside(root, entry["index"])
    ensure(
        path.stat().st_size == entry["bytes"] and index.stat().st_size == entry["index_bytes"],
        "Changed window part size",
    )
    ensure(sha(index) == entry["index_sha256"], "Changed index")
    rows = pq.ParquetFile(index).read().to_pylist()
    codes = [r["window_id"] for r in rows]
    ensure(
        codes == sorted(set(codes))
        and len(codes) == entry["entries"]
        and digest("".join(codes).encode()) == entry["ids"],
        "Wrong index IDs",
    )
    offset = frames = 0
    checksum = hashlib.sha256()
    with path.open("rb") as f:
        for j, row in enumerate(rows):
            ensure(row["offset"] == offset and row["size"] > 0, "Missing FLAC or trailing bytes")
            if full:
                data = f.read(row["size"])
                checksum.update(data)
                ensure(digest(data) == row["sha256"], "Changed audio object")
                if decode_all or j == 0:
                    decode(row, data)
            offset += row["size"]
            frames += row["frames"]
    ensure(
        (not full or checksum.hexdigest() == entry["sha256"])
        and offset == entry["bytes"]
        and frames == entry["frames"],
        "Window part or duration changed",
    )
    return rows


def check_audio(root, ids, full, decode_all):
    parts = read(root / "manifests/window_audio.json")
    ensure(
        {e["path"] for e in parts} == names(root, "window_audio")
        and {e["index"] for e in parts} == names(root, "window_index"),
        "Missing or extra window audio",
    )
    counts = Counter()
    for e in parts:
        pack = e["pack"]
        seq = counts[pack]
        counts[pack] += 1
        ensure(
            e["path"] == f"window_audio/{pack}/{seq:05d}.bin"
            and e["index"] == f"window_index/{pack}/{seq:05d}.parquet",
            "Misnumbered window file",
        )
        for row in check_blob(root, e, full, decode_all):
            ensure(
                ids[pack].pop(row["window_id"]) == (seq, row["frames"]),
                "Wrong window location or size",
            )
    ensure(all(x is None for group in ids.values() for x in group.values()), "Omitted local window")
    ensure(sum(map(len, ids.values())) == 1070485, "Unexpected number of upstream windows")
    return len(parts)


def inventory(root):
    info = root / "manifests"
    sums = {}

    def add(k, h):
        ensure(k not in sums and len(h) == 64, "Conflicting path or digest " + k)
        sums[k] = h

    masters = read(info / "recordings.json")
    for r in masters["recordings"] + masters["derived"]:
        for item in r["parts"]:
            add(item["path"], item["sha256"])
    for part in read(info / "window_audio.json"):
        add(part["path"], part["sha256"])
        add(part["index"], part["index_sha256"])
    for key, code in read(info / "evidence.json")["files"].items():
        add(key, code)
    for key, code in read(info / "observations.json").items():
        add(key, code)

    def visit(x):
        if isinstance(x, dict):
            if "assets" in x:
                for a in x["assets"]:
                    add(a["path"], a["sha256"])
            else:
                for v in x.values():
                    visit(v)

    for f in info.glob("*.json"):
        if f.stem in TABLES or f.stem.startswith(("history-", "auxiliary-")):
            visit(read(f))
    for folder in ("manifests", "tools", "downloads", "observations"):
        for f in names(root, folder):
            if f not in sums and "__pycache__" not in f:
                add(f, sha(root / f))
    for f in ("README.md", ".gitattributes"):
        add(f, sha(root / f))
    return "".join(f"{sums[name]}  {name}\n" for name in sorted(sums))


def verify(root, full=False, decode_all=False):
    lookup = inputs(root, full)
    readers = check_evidence(root, full)
    counts = tables(root, decode_all, full)
    clips, states = check_clips(root, lookup, decode_all)
    cases = check_receivers(root, lookup, decode_all)
    check_other(root, lookup, clips, decode_all)
    print("References, sessions and ledgers checked", flush=True)
    ids = check_windows(root, lookup, clips)
    parts = check_audio(root, ids, full, decode_all)
    return dict(
        files_by_split_rows=counts,
        status=states,
        receivers=dict(cases),
        recordings=len(lookup),
        parts=parts,
        reader_files=readers,
        window_count=3016241,
        stored_window_count=1945756,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--metadata", action="store_true")
    mode.add_argument("--decode-all", action="store_true")
    args = p.parse_args()
    ensure(
        (args.root / "SHA256SUMS").read_text("utf8") == inventory(args.root),
        "Digest inventory changed",
    )
    print(json.dumps(verify(args.root, not args.metadata, args.decode_all), indent=2))
