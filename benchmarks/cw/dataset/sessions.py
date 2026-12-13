"""Include prior CWformer listening windows and all time-aligned references."""

import argparse
import hashlib
import io
import statistics
import wave
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow as pa
from clips import compact
from windows import Shards, inventory, read, sha, write

LOCAL = {
    "receiver-views/new-20m-train": "new-20m/train",
    "receiver-views/new-20m-remaining": "new-20m/train",
    "receiver-views/new-20m-valid": "new-20m/valid",
    "receiver-views/new-40m-train": "new-40m/train",
    "receiver-views/new-40m-valid": "new-40m/valid",
    "local-carriers/new-20m-train": "local-carriers/new-20m",
    "local-carriers/new-40m-train": "local-carriers/new-40m",
    "receiver-views/local-development": "strict-field/rf-dev",
}
EXTERNAL = [
    "receiver-views/contest-reference",
    "receiver-views/replication",
    "continuous-field/train",
    "continuous-field/development",
    "continuous-field/confirmation",
    "greedy-field/archive",
    "local-carriers/rf-reference",
]
PARENT = pa.schema(
    [
        ("source_id", pa.string()),
        ("split", pa.string()),
        ("corpus", pa.string()),
        ("window_id", pa.string()),
        ("stream", pa.int32()),
        ("start_s", pa.float64()),
        ("end_s", pa.float64()),
        ("offset_hz", pa.float64()),
        ("rf_hz", pa.float64()),
        ("path", pa.string()),
        ("sample_rate", pa.int32()),
        ("view", pa.string()),
        ("sha256", pa.string()),
        ("wav_bytes", pa.binary()),
        ("distributed", pa.bool_()),
        ("case_ids", pa.list_(pa.string())),
        ("origin_json", pa.string()),
    ]
)
SESSION = pa.schema(
    [
        ("source_id", pa.string()),
        ("split", pa.string()),
        ("corpus", pa.string()),
        ("case_id", pa.string()),
        ("window_id", pa.string()),
        ("stream", pa.int32()),
        ("start_s", pa.float64()),
        ("end_s", pa.float64()),
        ("offset_hz", pa.float64()),
        ("rf_hz", pa.float64()),
        ("pitch_hz", pa.float64()),
        ("verified", pa.bool_()),
        ("text", pa.string()),
        ("status", pa.string()),
        ("tags", pa.list_(pa.string())),
        ("characters_json", pa.string()),
        ("handoffs_json", pa.string()),
        ("path", pa.string()),
        ("clock_origin_s", pa.float64()),
        ("sample_rate", pa.int32()),
        ("start_frame", pa.int64()),
        ("end_frame", pa.int64()),
        ("pcm_sha256", pa.string()),
        ("wav_bytes", pa.binary()),
        ("distributed", pa.bool_()),
    ]
)


def partition(src, a, b):
    start, stop = a * src["rate"], b * src["rate"]
    matches = [
        split
        for x, y, split in src["partition"]
        if start >= x - 1 and stop <= y + max(1, src["rate"] / 8000 + 0.5)
    ]
    if len(matches) != 1:
        raise ValueError(f"Ambiguous or out of range [{a}, {b}) in {src['file']}")
    return matches[0]


def audio(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Changed session audio " + str(path))
    with wave.open(io.BytesIO(data)) as f:
        if f.getnchannels() != 1 or f.getsampwidth() != 2:
            raise ValueError("Invalid PCM")
        return data, f.getframerate(), f.readframes(f.getnframes())


def waveform(pcm, sr, start, stop):
    left = round(start * sr)
    right = min(round(stop * sr), len(pcm) // 2)
    if left < 0 or right <= left or abs(stop * sr - right) > 2 or len(pcm) % 2:
        raise ValueError(f"Outside PCM {start} {stop} {len(pcm) / 2 / sr}")
    raw = pcm[left * 2 : right * 2]
    stream = io.BytesIO()
    with wave.open(stream, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(raw)
    return dict(
        start_frame=left,
        end_frame=right,
        sample_rate=sr,
        pcm_sha256=hashlib.sha256(raw).hexdigest(),
        wav_bytes=stream.getvalue(),
    )


def case(sink, c, common, src, origin, pcm=None, sr=None):
    a, b = origin + c["start"], origin + c["end"]
    exact = c["text"].strip()
    status = "verified" if exact else "empty reference"
    if not exact and not any("unkeyed" in tag for tag in c["tags"]):
        raise ValueError("Unknown silent reference " + c["id"])
    if partition(src, a, b) != common["split"] or (
        c["source"] not in (common["source_id"], src.get("event"))
    ):
        raise ValueError("Wrong case provenance " + c["id"])
    pitches = [ch["pitch"] for ch in c["characters"] if ch.get("pitch")]
    fields = {} if pcm is None else waveform(pcm, sr, c["start"], c["end"])
    sink.add(
        dict(
            **common,
            **fields,
            case_id=c["id"],
            start_s=a,
            end_s=b,
            clock_origin_s=origin,
            pitch_hz=statistics.median(pitches) if pitches else None,
            status=status,
            verified=bool(exact),
            text=exact or None,
            tags=c["tags"],
            path=c["path"],
            characters_json=compact(c["characters"]),
            handoffs_json=compact(c.get("handoffs", [])),
        ),
        len(fields.get("wav_bytes", b"")),
    )
    return status


def local(cw, n, x, srcs, byid, parents, clips):
    root = cw / "runs" / LOCAL[n]
    windows = x.get("reviewed_windows") or {s["blind_id"]: s for s in x["survey"]}
    if set(windows) != {Path(f["path"]).stem for f in x["files"]}:
        raise ValueError("Session file mismatch")
    results = Counter()
    for f in x["files"]:
        ident = Path(f["path"]).stem
        w = windows[ident]
        src = srcs[w["source"]]
        a = w.get("start_frame", 0) / src["rate"]
        b = w.get("end_frame", src["frames"]) / src["rate"]
        off = w.get("native_offset_hz", w.get("frequency_offset_hz"))
        rows = byid.pop(ident, [])
        shared = dict(
            corpus=n,
            window_id=ident,
            source_id=w["source"],
            split=partition(src, a, b),
            stream=0,
            offset_hz=off,
            rf_hz=src["center_hz"] + off,
            distributed=True,
        )
        primary = "audio" if n != "receiver-views/local-development" else "blind"
        views = {primary: f["sha256"]}
        if "reader_sha256" in w:
            views["blind"] = w["reader_sha256"]
        if "narrow_sha256" in w:
            views["narrow"] = w["narrow_sha256"]
        for view, digest in views.items():
            data, sr, pcm = audio(root / view / f["path"], digest)
            if abs(len(pcm) / 2 / sr - (b - a)) > 0.001:
                raise ValueError("Wrong parent clock " + f["path"])
            parents.add(
                dict(
                    **shared,
                    start_s=a,
                    end_s=b,
                    view=view,
                    sha256=digest,
                    sample_rate=sr,
                    wav_bytes=data,
                    path=f["path"],
                    origin_json=compact(w),
                    case_ids=[r["id"] for r in rows],
                ),
                len(data),
            )
            if view == primary:
                for c in rows:
                    results[case(clips, c, shared, src, a, pcm, sr)] += 1
    return results


def external(n, x, srcs, byid, parents, clips):
    files = {r["path"]: r["sha256"] for r in x["files"]}
    windows = x.get("reviewed_windows")
    if not windows:
        windows = {
            ident: dict(source=rr[0]["source"], path=rr[0]["path"]) for ident, rr in byid.items()
        }
    results = Counter()
    for ident, w in windows.items():
        src = srcs[w["source"]]
        origin = w.get("original_start_frame", 0) / src["rate"]
        off = w.get("original_offset_hz")
        rows = byid.pop(ident, [])
        if "original_sha256" in w:
            check = w["original_sha256"]
            if w["native_sha256"] != files[w["path"]]:
                raise ValueError("Native RF digest mismatch")
        else:
            check = files[w["path"]]
        if src["original_sha256"] != check:
            raise ValueError("Wrong session origin")
        a = origin + w.get("start", 0)
        b = origin + w.get("end", src["frames"] / src["rate"])
        common = dict(
            corpus=n,
            window_id=ident,
            source_id=src["sha256"],
            split=partition(src, a, b),
            stream=w.get("channel", 0),
            offset_hz=off,
            rf_hz=src["center_hz"] + off
            if off is not None and src.get("center_hz") is not None
            else None,
            distributed=False,
        )
        views = {"blind": w["sha256"]} if "sha256" in w else {"upstream": check}
        if "native_sha256" in w:
            views["audio"] = w["native_sha256"]
        for view, digest in views.items():
            parents.add(
                dict(
                    **common,
                    start_s=a,
                    end_s=b,
                    view=view,
                    sha256=digest,
                    path=w["path"],
                    origin_json=compact(w),
                    case_ids=[r["id"] for r in rows],
                )
            )
        for c in rows:
            results[case(clips, c, common, src, origin)] += 1
    return results


def build(cw, out, only):
    srcs = inventory()
    events = {r["event"]: r for r in srcs.values() if "event" in r}
    meta = {}
    for n in only or [*LOCAL, *EXTERNAL]:
        path = cw / "benchmarks" / (n + ".json")
        x = read(path)
        byid = defaultdict(list)
        for c in x["cases"]:
            byid[c.get("window", Path(c["path"]).stem)].append(c)
        if len(x["cases"]) != len({c["id"] for c in x["cases"]}):
            raise ValueError("Repeated case ID")
        prefix = n.replace("/", "-") + "__"
        parents = Shards(out / "receivers", PARENT, max_bytes=135_000_000, prefix=prefix)
        clips = Shards(out / "sessions", SESSION, max_bytes=180_000_000, prefix=prefix)
        states = (
            local(cw, n, x, srcs, byid, parents, clips)
            if n in LOCAL
            else external(n, x, events, byid, parents, clips)
        )
        if byid or sum(states.values()) != len(x["cases"]):
            raise ValueError("Missing session")
        meta[n] = dict(
            cases=clips.finish(),
            windows=parents.finish(),
            states=states,
            relative_path=path.relative_to(cw).as_posix(),
            input_sha256=sha(path),
        )
        print(n, states, parents.counts, flush=True)
    if not only and sum(sum(m["states"].values()) for m in meta.values()) != 14251:
        raise ValueError("Incomplete sessions")
    write(out / "manifests/sessions.json", meta)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cw", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--only", nargs="+", choices=[*LOCAL, *EXTERNAL])
    args = p.parse_args()
    build(args.cw, args.out, args.only)
