"""Export pre-survey listening windows and retired trial cuts, retaining alternate readings."""

import argparse
import hashlib
import io
import json
import sys
import tarfile
import wave
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyarrow as pa
from clips import CW, compact
from rebuild_views import ARCHIVE_SHA, IQ_ARCHIVE, PRIOR
from windows import ACCEPTED, Shards, inventory, lines, numbers, read, sha, write

sys.path.insert(0, str(Path.cwd()))
FIELDS = pa.schema(
    [
        ("part", pa.string()),
        ("trial_id", pa.string()),
        ("source_id", pa.string()),
        ("split", pa.string()),
        ("start_s", pa.float64()),
        ("end_s", pa.float64()),
        ("offset_hz", pa.float64()),
        ("rf_hz", pa.float64()),
        ("af_hz", pa.float64()),
        ("tone_hz", pa.float64()),
        ("sample_rate", pa.int32()),
        ("status", pa.string()),
        ("verified_clips", pa.list_(pa.string())),
        ("proposed_text", pa.string()),
        ("observations_json", pa.string()),
        ("acquisition", pa.string()),
        ("archived_sha256", pa.string()),
        ("sha256", pa.string()),
        ("pcm_sha256", pa.string()),
        ("wav_bytes", pa.binary()),
        ("distributed", pa.bool_()),
    ]
)
DEC5 = PRIOR / "hdsdr-dec05"
DEC6 = PRIOR / "dec06-20m"
TARGET = PRIOR / "targeted-rescan"


def pcm_wave(pcm):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(pcm)
    return b.getvalue()


def wave_pcm(data):
    with wave.open(io.BytesIO(data)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 8000):
            raise ValueError("Wrong history audio format")
        z = w.readframes(w.getnframes())
        if len(z) != 2 * w.getnframes():
            raise ValueError("Incomplete historical waveform")
        return z


def named(rows):
    return {r["id"]: r for r in rows}


@lru_cache(maxsize=1)
def original():
    return named(read(CW / "corpus.json")["recordings"])


def io_lines(path):
    with path.open("rb") as f:
        yield from map(json.loads, f)


class Export:
    def __init__(self, part, out):
        self.sink = Shards(out / "history", FIELDS, max_bytes=150_000_000, prefix=part + "__")
        self.part = part
        self.sources = inventory()
        self.by_file = {r["file"]: s for s, r in self.sources.items()}
        self.seen = set()
        self.counts = Counter()

    def one(
        self,
        ident,
        source,
        start,
        offset,
        pitch,
        data,
        notes,
        clips=(),
        proposed=None,
        expected=None,
        retired=False,
        method="recreated",
    ):
        if ident in self.seen or not data:
            raise ValueError("Invalid history identity " + ident)
        self.seen.add(ident)
        pcm = wave_pcm(data)
        src = self.sources[source]
        if "original_sha256" in src:
            raise ValueError("External playback is excluded")
        (part,) = [
            q
            for q in src["partition"]
            if q[0] / src["rate"] - 0.001 <= start
            and start + len(pcm) / 16000 <= q[1] / src["rate"] + 0.001
        ]
        if start < 0 or start + len(pcm) / 16000 > src["frames"] / src["rate"] + 0.001:
            raise ValueError(
                "Outside source "
                + ident
                + " "
                + str(start + len(pcm) / 16000 - src["frames"] / src["rate"])
            )
        rf, af = numbers(src, offset)
        digest = hashlib.sha256(data).hexdigest()
        if expected and expected != digest:
            if method == "preserved":
                raise ValueError("Changed preserved original")
            method = "recreated, different bytes"
        if expected == digest:
            method = "matched historical hash"
        self.counts[method] += 1
        state = (
            "superseded"
            if retired
            else "verified intervals"
            if clips
            else "unverified reading"
            if proposed
            else "untranscribed"
        )
        self.sink.add(
            dict(
                part=self.part,
                trial_id=ident,
                source_id=source,
                split=part[2],
                start_s=start,
                end_s=start + len(pcm) / 16000,
                offset_hz=offset,
                rf_hz=rf,
                af_hz=af,
                tone_hz=pitch,
                sample_rate=8000,
                status=state,
                verified_clips=list(clips),
                proposed_text=proposed or None,
                observations_json=compact(notes),
                acquisition=method,
                archived_sha256=expected,
                sha256=digest,
                pcm_sha256=hashlib.sha256(pcm).hexdigest(),
                wav_bytes=data,
                distributed=True,
            ),
            len(data),
        )

    def finish(self, n):
        if len(self.seen) != n:
            raise ValueError(f"{self.part} is incomplete, {len(self.seen)} of {n} rows")
        print(self.part, n, self.counts, flush=True)
        return dict(**self.sink.finish(), integrity=self.counts)


def december5(e, cache):
    work = Path("recordings/work-dec5")
    info = {
        **named(r for r in io_lines(work / "a/attempts.jsonl") if "id" in r),
        **named(io_lines(work / "a/recovery-first.jsonl")),
        **named(io_lines(work / "b/combined.jsonl")),
    }
    captures = {
        "A": "HDSDR_20261205_231914Z_7040kHz_RF.wav",
        "B": "HDSDR_20261206_000459Z_7040kHz_RF.wav",
    }
    decision = named(lines(DEC5 / "trial-dispositions.jsonl.gz"))
    with tarfile.open(DEC5 / "review-evidence.tar.gz") as t:
        raw = t.extractfile("blind-reads.jsonl")
        for r in map(json.loads, raw):
            k = r["id"]
            a = info.pop(k)
            d = decision.pop(k)
            if (d["capture_start_frame"], d["rf_hz"]) != (a["capture_start_frame"], a["rf_hz"]):
                raise ValueError("Changed source clock " + k)
            data = (work / "blind" / (k + ".wav")).read_bytes()
            if abs(len(wave_pcm(data)) / 16000 - r["duration"]) > 0.001:
                raise ValueError("Duration mismatch")
            e.one(
                k,
                e.by_file[captures[k[0]]],
                d["capture_start_frame"] / 48000,
                d["rf_hz"] - 7040000,
                a["tone_hz"],
                data,
                dict(blind=r, first=a, decision=d),
                d["scored"],
                r["text"],
                method="preserved",
            )
    if info or decision:
        raise ValueError("Incomplete first or blind pass")
    return e.finish(9152)


def december6(e, cache):
    trials = named(lines(DEC6 / "hdsdr-blind-reads.jsonl.gz"))
    decisions = named(lines(DEC6 / "hdsdr-dispositions.jsonl.gz"))
    hand = defaultdict(list)
    for r in lines(DEC6 / "hdsdr-hand-reads.jsonl.gz"):
        hand[r["id"]].append(r)
    keys = defaultdict(list)
    for r in lines(DEC6 / "decisions.jsonl.gz"):
        keys[r["id"]].append(r["clip_id"])
    source = None
    for r in lines(DEC6 / "hdsdr-first-passes.jsonl.gz"):
        k = r["id"]
        b = trials.pop(k)
        d = decisions.pop(k)
        source = r["capture_sha256"]
        e.one(
            k,
            source,
            r["start_s"],
            r["offset_hz"],
            r["tone_hz"],
            (cache / "dec06" / (k + ".wav")).read_bytes(),
            dict(first=r, blind=b, decision=d, hand=hand[k]),
            keys[k],
            b.get("text"),
            r["trial_sha256"],
        )
    for row in lines(DEC6 / "hdsdr-retuned-reads.jsonl.gz"):
        r = row["trial"]
        k = r["id"]
        e.one(
            k,
            source,
            r["start_s"],
            r["offset_hz"],
            r["tone_hz"],
            (cache / "dec06" / (k + ".wav")).read_bytes(),
            row,
            keys[k],
            row["blind"].get("text"),
            r["trial_sha256"],
        )
    if trials or decisions or e.counts["matched historical hash"] != 2446:
        raise ValueError("Historical WAV hash or identifier changed")
    return e.finish(2446)


def targeted(e, cache):
    decisions = {r["trial"]: r for r in lines(TARGET / "decisions.jsonl.gz")}
    first = {r["trial"]: r for r in lines(TARGET / "first-passes.jsonl.gz")}
    blind = named(lines(TARGET / "blind-reads.jsonl.gz"))
    for r in [*lines(TARGET / "review-packs.jsonl.gz"), *read(TARGET / "web-gaps.json")]:
        if "first" in r:
            k = r["id"]
            source = original()[r["recording_id"]]["sha256"]
            start, offset, tone, group = r["first"] / 8000, r["pitch"], r["pitch"], "web"
        else:
            k = r["anon"]
            source = e.by_file[r["file"]]
            start, offset, tone, group = (
                r["start_s"],
                r["offset_hz"],
                r["target_hz"],
                str(r["batch"]),
            )
        d = decisions.pop(k)
        a = first.pop(k)
        b = blind.pop(k)
        path = cache / "targeted" / group / (k + ".wav")
        e.one(
            k,
            source,
            start,
            offset,
            tone,
            path.read_bytes(),
            dict(first=a, blind=b, decision=d, render=r),
            [q["id"] for q in d["clips"]],
            expected=r["wav_sha256"],
            method="preserved",
        )
    if first or blind or decisions:
        raise ValueError("Orphan review entries")
    return e.finish(135)


def november29(e, cache):
    checks = named(read(cache / "nov29/check.json")["digests"])
    if sha(IQ_ARCHIVE) != ARCHIVE_SHA:
        raise ValueError("Unexpected historical archive")
    keys = defaultdict(list)
    for r in io_lines(PRIOR / "nov29/decisions.jsonl"):
        keys[r["id"]].append(r["clip_id"])
    with tarfile.open(IQ_ARCHIVE) as t:
        for r in map(json.loads, t.extractfile("blind-manifest.jsonl")):
            k = r["id"]
            source = e.by_file[r["source"]]
            data = (cache / "nov29/audio" / (k + ".wav")).read_bytes()
            expected = checks.pop(k)
            if hashlib.sha256(data).hexdigest() != expected["sha256"]:
                raise ValueError("Rebuilt data changed")
            e.one(
                k,
                source,
                r["start"],
                r["rf_hz"] - e.sources[source]["center_hz"],
                r["tone_hz"],
                data,
                dict(view=r, check=expected),
                keys[k],
                expected=expected["original_sha256"],
            )
    if checks:
        raise ValueError("Extra reconstruction")
    return e.finish(10476)


def prior_channels(e, cache):
    from morse_decode import wideband

    coverage = {r["file"]: r for r in read(PRIOR / "source-coverage.json")}
    by_name = {r["file"]: r for r in original().values() if "channel" not in r}
    candidates = defaultdict(list)
    for r in io_lines(PRIOR / "source-candidates.jsonl"):
        candidates[r["candidate"]].append(r)
    guides = {r["candidate"]: r for r in lines(PRIOR / "candidate-evidence.jsonl.gz")}
    review = defaultdict(list)
    for k, rows in candidates.items():
        review[rows[0]["recording"]].append((k, rows))
    attempted = set()
    for j, r in enumerate(lines(PRIOR / "source-attempts.jsonl.gz")):
        src = coverage[r["file"]]
        source = src["source_sha256"]
        name = r["file"]
        path = Path("recordings") / name
        candidates = [u for u in src["tracks"] if u["hz"] == r["hz"]]
        if len(candidates) != 1:
            raise ValueError("Unclear frequency")
        channel = candidates[0].get("source_channel")
        channel = channel or (by_name[name]["id"] if name in by_name else None)
        rec = original()[channel] if channel else {}
        ch = rec.get("channel", {})
        if name in by_name:
            pcm = wave_pcm(path.read_bytes())
            data = pcm_wave(pcm)
            pitch = r["hz"]
        else:
            cap = wideband.Capture.open(path, mode=src["mode"])
            pitch = ch.get("tone_hz", 700)
            y, _ = wideband.render(cap, r["hz"], ch.get("filter_hz", 130), pitch)
            pcm = np.rint(np.clip(y, -1, 32767 / 32768) * 32768).astype("<i2").tobytes()
            data = pcm_wave(pcm)
        key = channel or f"unassigned-{j:03d}"
        if key in attempted:
            key += f"-{j:03d}"
        attempted.add(key)
        e.one(
            key,
            source,
            0,
            r["hz"],
            pitch,
            data,
            dict(attempt=r, channel=ch),
            [q["id"] for q in rec.get("clips", [])],
            expected=rec.get("sha256") if ch else None,
        )
        for k, rr in review.pop(channel, []):
            left, right = rr[0]["review_frames"]
            ev = guides.pop(k)
            e.one(
                k,
                source,
                left / 8000,
                r["hz"],
                pitch,
                pcm_wave(pcm[left * 2 : right * 2]),
                dict(evidence=ev, readings=rr),
                [v["clip"] for v in rr if v.get("clip")],
                rr[0].get("source_reader"),
                ev.get("reviewed_wav_sha256"),
            )
    if e.counts["recreated, different bytes"]:
        raise ValueError("Mismatch with archived channel or candidate waveform")
    if review or guides:
        raise ValueError("Unmatched candidates " + str(list(review)))
    return e.finish(289)


def retired(e, cache, work, cw):
    current = {}
    for p in sorted(ACCEPTED.glob("*-catalog.jsonl.gz")):
        for r in lines(p):
            for c in r["clips"]:
                current[c["id"]] = (c["pcm_sha256"], c["text"])
    total = 0
    for p in (work / "pilot-clips", cw / "runs/field5/previous"):
        auth = read(p / "lock.json")
        for item in ("catalog", "evidence"):
            if sha(p / (item + ".jsonl.gz")) != auth[item]:
                raise ValueError("Pilot archive changed")
        evidence = lines(p / "evidence.jsonl.gz")
        for r in lines(p / "catalog.jsonl.gz"):
            ch = r["channel"]
            for c in r["clips"]:
                k = c["id"]
                guide = next(evidence)
                if guide["id"] != k:
                    raise ValueError("Pilot mapping changed")
                if k in current:
                    if (c["pcm_sha256"], c["text"]) != current[k]:
                        raise ValueError("Clashing cuts")
                    continue
                data = (p / "audio" / (k + ".wav")).read_bytes()
                if hashlib.sha256(wave_pcm(data)).hexdigest() != c["pcm_sha256"]:
                    raise ValueError("Changed trial PCM")
                e.one(
                    k,
                    ch["capture_sha256"],
                    ch["render_start_capture_seconds"] + c["start_frame"] / 8000,
                    ch["offset_hz"],
                    ch["tone_hz"],
                    data,
                    dict(clip=c, channel=ch, evidence=guide, source=p.name),
                    proposed=c["text"],
                    retired=True,
                    method="preserved",
                )
                total += 1
        if next(evidence, None) is not None:
            raise ValueError("Unexpected evidence")
    return e.finish(total)


TASKS = {
    "nov29": november29,
    "dec05": december5,
    "dec06": december6,
    "targeted": targeted,
    "channels": prior_channels,
    "retired": retired,
}

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("cache", type=Path)
    p.add_argument("work", type=Path)
    p.add_argument("cw", type=Path)
    p.add_argument("--parts", nargs="+", choices=TASKS, default=list(TASKS))
    a = p.parse_args()
    for part in a.parts:
        exporter = Export(part, a.out)
        if part == "retired":
            result = retired(exporter, a.cache, a.work, a.cw)
        else:
            result = TASKS[part](exporter, a.cache)
        write(a.out / ("manifests/history-" + part + ".json"), result)
