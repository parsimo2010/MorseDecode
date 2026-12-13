"""Account for earlier auxiliary waveform collections and alternative annotations."""

import argparse
import collections
import hashlib
import io
import wave
from pathlib import Path

import pyarrow as pa
from clips import CW, compact
from sessions import partition, waveform
from windows import Shards, inventory, read, sha, write

FIELDS = pa.schema(
    [
        ("group", pa.string()),
        ("item_id", pa.string()),
        ("split", pa.string()),
        ("source_id", pa.string()),
        ("source_ids", pa.list_(pa.string())),
        ("parent_ids", pa.list_(pa.string())),
        ("start_s", pa.float64()),
        ("end_s", pa.float64()),
        ("offset_hz", pa.float64()),
        ("rf_hz", pa.float64()),
        ("tone_hz", pa.float64()),
        ("rate", pa.int32()),
        ("frames", pa.int64()),
        ("verified", pa.bool_()),
        ("text", pa.string()),
        ("proposed_text", pa.string()),
        ("status", pa.string()),
        ("origin_json", pa.string()),
        ("pcm_sha256", pa.string()),
        ("sha256", pa.string()),
        ("wav_bytes", pa.binary()),
        ("distributed", pa.bool_()),
    ]
)


def wave_info(data):
    with wave.open(io.BytesIO(data)) as f:
        if f.getsampwidth() != 2 or f.getnchannels() != 1:
            raise ValueError("Expected mono PCM16")
        pcm = f.readframes(f.getnframes())
        if len(pcm) != f.getnframes() * 2:
            raise ValueError("Short WAV")
        return dict(
            rate=f.getframerate(),
            frames=f.getnframes(),
            pcm_sha256=hashlib.sha256(pcm).hexdigest(),
            sha256=hashlib.sha256(data).hexdigest(),
        )


class Auxiliary:
    def __init__(self, cw, out):
        self.cw = cw
        self.srcs = inventory()
        self.encoder = Shards(out / "auxiliary", FIELDS, max_bytes=110_000_000)
        self.archives = {}
        self.clips = {}
        self.observed = collections.Counter()
        self.keys = set()
        old = read(CW / "corpus.json")
        for r in old["recordings"]:
            ch = r.get("channel", {})
            t0 = ch.get("render_start_capture_seconds", 0)
            src = ch.get("capture_sha256", r["sha256"])
            if r["id"].endswith("-offair-qrn"):
                src = next(
                    k for k, v in self.srcs.items() if v["file"] == "freesound-165450-offair.wav"
                )
            self.archives[r["id"]] = src
            for c in r["clips"]:
                self.clips[c["id"]] = dict(
                    source_id=src,
                    offset_hz=ch.get("offset_hz"),
                    rf_hz=ch.get("rf_hz"),
                    start_s=t0 + c["start_frame"] / 8000,
                    end_s=t0 + c["end_frame"] / 8000,
                    pcm_sha256=c["pcm_sha256"],
                    text=c["text"],
                )
        if len(self.clips) != 7740:
            raise ValueError("Original catalog missing clips")

    def add(
        self,
        group,
        ident,
        data,
        details,
        split,
        status,
        ids,
        parents,
        verified=False,
        text=None,
        proposed=None,
        include=True,
        **kwargs,
    ):
        if (group, ident) in self.keys:
            raise ValueError(f"Duplicate auxiliary identity {group} {ident}")
        if not include and not all("event" in self.srcs[i] for i in ids):
            raise ValueError("Local auxiliary omitted")
        if include and any("event" in self.srcs[i] for i in ids):
            raise ValueError("Cannot include a provider's audio")
        fields = wave_info(data)
        self.keys.add((group, ident))
        self.observed[group] += 1
        self.encoder.add(
            dict(
                group=group,
                item_id=ident,
                split=split,
                source_id=ids[0] if len(set(ids)) == 1 else None,
                source_ids=ids,
                parent_ids=parents,
                origin_json=compact(details),
                **fields,
                verified=verified,
                text=text,
                proposed_text=proposed,
                status=status,
                distributed=include,
                wav_bytes=data if include else None,
                **kwargs,
            ),
            len(data) if include else 0,
        )
        return fields

    def challenge(self):
        for name in ["v3-challenge-valid", "v3-challenge-test", "receiver-views/diagnostic"]:
            root = self.cw / "runs" / name
            doc = read(root / "cases.json")
            for c in doc["cases"]:
                clip = c["clip"]
                parent = self.clips[c["parent"]]
                if clip["text"] != parent["text"] or clip["split"] != doc["split"]:
                    raise ValueError("Changed parent")
                ids = [c["parent"]] + ([c["rival"]] if c.get("rival") else [])
                data = (root / "audio" / (clip["id"] + ".wav")).read_bytes()
                ref = dict(c)
                ref.pop("classical", None)
                ref["seed_for_set"] = doc["seed"]
                fields = self.add(
                    name,
                    clip["id"],
                    data,
                    ref,
                    doc["split"],
                    "transformed parent target",
                    [self.clips[p]["source_id"] for p in ids],
                    ids,
                    False,
                    proposed=clip["text"],
                    start_s=parent["start_s"],
                    end_s=parent["end_s"],
                    rf_hz=parent["rf_hz"],
                    offset_hz=parent["offset_hz"],
                    tone_hz=c.get("receiver", {}).get("pitch_hz"),
                )
                if fields["pcm_sha256"] != clip["sha"] or fields["frames"] != clip["frames"]:
                    raise ValueError("Challenge changed")

    def turns(self):
        base = self.cw / "runs"
        for doc in ["handoffs", "natural-handoffs"]:
            for case in read(base / "v3-publication" / (doc + ".json"))["cases"]:
                name = case["id"]
                data = (base / "v3-handoff-audio" / (name + ".wav")).read_bytes()
                origins = []
                ids = []
                keys = []
                refs = []
                for turn in case["turns"]:
                    t = dict(turn)
                    if "recording_id" in turn:
                        code = self.archives[turn["recording_id"]]
                        t.update(
                            source_id=code,
                            start_s=turn["source_start"] / 8000,
                            end_s=turn["source_end"] / 8000,
                        )
                        keys.append(turn["recording_id"])
                        ids.append(code)
                    elif turn.get("clip_id"):
                        key = turn["clip_id"]
                        keys.append(key)
                        ref = self.clips[key]
                        if turn["text"] != ref["text"]:
                            raise ValueError("Mismatched constructed turn")
                        ids.append(ref["source_id"])
                        t["parent"] = ref
                    origins.append(t)
                    refs.append(turn["text"])
                live = doc == "natural-handoffs"
                split = (
                    "valid"
                    if live
                    else ("original_holdout" if "recorded-operators" in name else "test")
                )
                status = (
                    "recorded exchange"
                    if live
                    else "assembled reference"
                    if ids
                    else "synthetic test"
                )
                text = " ".join(refs)
                fields = self.add(
                    "handoffs",
                    name,
                    data,
                    origins,
                    split,
                    status,
                    ids,
                    keys,
                    verified=live,
                    text=text if live else None,
                    proposed=None if live else text,
                    start_s=origins[0].get("start_s"),
                    end_s=origins[-1].get("end_s"),
                )
                if abs(fields["frames"] / fields["rate"] - case["seconds"]) > 1e-5:
                    raise ValueError("Wrong handoff duration")

    def edges(self):
        cohorts = {
            "20m-development": "receiver-views/new-20m-valid",
            "40m-development": "receiver-views/new-40m-valid",
            "confirmation": "continuous-field/confirmation",
            "replication": "receiver-views/replication",
        }
        events = {r["event"]: r for r in self.srcs.values() if "event" in r}
        cases = {}
        for key, name in cohorts.items():
            file = self.cw / "benchmarks" / (name + ".json")
            doc = read(file)
            cases[key] = ({c["id"]: c for c in doc["cases"]}, doc["reviewed_windows"], sha(file))
        for code, e in read(self.cw / "benchmarks/local-carriers/edge-cases.json").items():
            rows, windows, digest = cases[e["cohort"]]
            case = rows[e["case"]]
            w = windows[case["window"]]
            if digest != e["manifest"] or e["source"] != case["source"]:
                raise ValueError("Invalid edge excerpt")
            data = (self.cw / "runs/local-carriers/edges/audio" / (code + ".wav")).read_bytes()
            src = events.get(e["source"]) or self.srcs[e["source"]]
            info = wave_info(data)
            off = w.get("native_offset_hz")
            origin = w.get("start_frame", 0) / src["rate"]
            a = origin + e["start"]
            b = a + info["frames"] / 8000
            if e["audio_sha256"] != info["sha256"] or abs(b - (origin + case["end"])) > 0.0002:
                raise ValueError(f"Invalid crop or time {code}")
            details = dict(
                e,
                window=case["window"],
                corpus=cohorts[e["cohort"]],
                relative_start=round((e["start"] - w.get("start", 0)) * 8000),
            )
            self.add(
                "edge-audit",
                code,
                data,
                details,
                partition(src, a, b),
                "reviewed case excerpt",
                [src["sha256"]],
                [e["case"]],
                True,
                text=case["text"],
                include="event" not in src,
                start_s=a,
                end_s=b,
                offset_hz=off,
                rf_hz=src["center_hz"] + off if off is not None else None,
            )

    def intervals(self):
        for band in ("20m", "40m"):
            root = self.cw / "runs" / ("new-" + band) / "train"
            survey = read(root / "survey.json")
            src = self.srcs[survey["source"]]
            plans = collections.defaultdict(list)
            for name in ("training", "reviewed-training", "initial-reviewed-preview"):
                file = root / (name + ".json")
                if not file.exists():
                    continue
                doc = read(file)
                if doc["source"] != survey["source"] or doc["rate"] != 8000:
                    raise ValueError("Unrecognized training station")
                for kind in ["examples", "receiver_beds"]:
                    for number, ex in enumerate(doc[kind]):
                        sig = (ex["channel"], ex["start"], ex["stop"])
                        plans[sig].append(dict(file=name, kind=kind, index=number, entry=ex))
            last = None
            for (channel, a, b), rows in sorted(plans.items()):
                w = survey["channels"][channel]
                if last != channel:
                    last = channel
                    path = root / "blind" / w["path"]
                    if sha(path) != w["reader_sha256"]:
                        raise ValueError("Wrong receiver")
                    with wave.open(str(path)) as f:
                        if f.getframerate() != 8000:
                            raise ValueError("Wrong receiver clock")
                        pcm = f.readframes(f.getnframes())
                lo = (w["start_frame"] + a * 6) / 48000
                hi = (w["start_frame"] + b * 6) / 48000
                if partition(src, lo, hi) != "train":
                    raise ValueError("Possibly reserved clip")
                data = waveform(pcm, 8000, a / 8000, b / 8000)["wav_bytes"]
                code = f"{band}-{channel}-{a}-{b}"
                off = w["native_offset_hz"]
                vetted = {r["entry"]["text"] for r in rows if r["entry"].get("reference_case")}
                teacher = {
                    r["entry"]["text"]
                    for r in rows
                    if not r["entry"].get("reference_case") and "text" in r["entry"]
                }
                if len(vetted) > 1 or len(teacher) > 1:
                    raise ValueError("Conflicting historical intervals")
                ids = sorted(
                    {r["entry"]["reference_case"] for r in rows if r["entry"].get("reference_case")}
                )
                self.add(
                    "legacy-intervals",
                    code,
                    data,
                    rows,
                    "train",
                    "reference case"
                    if vetted
                    else "pseudo-label"
                    if teacher
                    else "receiver background",
                    [src["sha256"]],
                    [channel] + ids,
                    verified=bool(vetted),
                    text=next(iter(vetted), None),
                    proposed=next(iter(teacher), None),
                    start_s=lo,
                    end_s=hi,
                    offset_hz=off,
                    rf_hz=src["center_hz"] + off,
                )

    def paired(self):
        folder = CW / "synthetic"
        entries = read(folder / "corpus.json")["recordings"]
        if len(entries) != 516:
            raise ValueError("Unexpected paired catalog")
        for r in entries:
            details = r["derivation"]
            p = details["parent_clip_id"]
            parent = self.clips[p]
            (c,) = r["clips"]
            code = parent["source_id"]
            src = self.srcs[code]
            if c["text"] != parent["text"] or parent["pcm_sha256"] != details["parent_pcm_sha256"]:
                raise ValueError("Paired reference changed")
            data = (folder / "audio" / r["file"]).read_bytes()
            # All 516 are in the public development suite. Prevent their
            # inclusion in a training split even when the parent is eligible.
            split = partition(src, parent["start_s"], parent["end_s"])
            status = "published development derivative"
            fields = self.add(
                "paired",
                c["id"],
                data,
                dict(**r, parent_split=split),
                "valid",
                status,
                [code],
                [p],
                proposed=c["text"],
                start_s=parent["start_s"],
                end_s=parent["end_s"],
                offset_hz=parent["offset_hz"],
                rf_hz=parent["rf_hz"],
                tone_hz=c.get("measurements", {}).get("tone_hz"),
            )
            if fields["pcm_sha256"] != c["pcm_sha256"] or r["sha256"] != fields["sha256"]:
                raise ValueError("Damaged paired waveform")

    def boundaries(self, work):
        from windows import ACCEPTED, REVIEW, lines

        for pack in ["cedar", "willow"]:
            path = REVIEW / "boundaries" / (pack + "-key.json")
            lock = read(REVIEW / "boundaries" / (pack + "-lock.json"))
            if sha(path) != lock["sha256"]:
                raise ValueError("Changed gap review")
            records = read(path)
            selected = {r["second"]["group"] for r in records}
            channels = {}
            for part in lock["parts"]:
                for rec in lines(ACCEPTED / (part + "-catalog.jsonl.gz")):
                    for clip in rec["clips"]:
                        if clip["id"] in selected:
                            channels[clip["id"]] = rec["channel"]
            for r in records:
                ident = r["id"]
                group = r["second"]["group"]
                ch = channels[group]
                if ch["review_id"] != r["view"] or r["earlier"]["source"] != ch["capture_sha256"]:
                    raise ValueError("Wrong listener window")
                data = (work / ("anonymous-" + pack) / "audio" / (ident + ".wav")).read_bytes()
                if hashlib.sha256(b"8000/2/" + data[44:]).hexdigest() != ident:
                    raise ValueError("Unexpected listener PCM")
                code = ch["capture_sha256"]
                src = self.srcs[code]
                a = ch["bounds_48k"][0] / 48000 + (r["center"] - r["radius"]) / 8000
                b = a + 2 * r["radius"] / 8000
                local = "event" not in src
                self.add(
                    "boundary-audit",
                    ident,
                    data,
                    dict(**r, channel=ch),
                    partition(src, a, b),
                    "partial reading of a gap or key",
                    [code],
                    [group, r["earlier"]["group"]],
                    include=local,
                    start_s=a,
                    end_s=b,
                    offset_hz=ch["offset_hz"],
                    rf_hz=ch.get("rf_hz"),
                    tone_hz=700,
                )

    def finish(self, out):
        outdir = out / "manifests"
        result = self.encoder.finish()
        write(outdir / "auxiliary.json", dict(**result, groups=self.observed))
        print(self.observed)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cw", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--work", type=Path)
    a = p.parse_args()
    export = Auxiliary(a.cw, a.out)
    if a.work:
        export.encoder.prefix = "audit__"
        export.paired()
        export.boundaries(a.work)
        write(
            a.out / "manifests/auxiliary-audit.json",
            dict(**export.encoder.finish(), groups=export.observed),
        )
        print(export.observed)
        raise SystemExit(0)
    for task in ("challenge", "turns", "edges", "intervals"):
        getattr(export, task)()
        print(task, len(export.keys), flush=True)
    export.finish(a.out)
