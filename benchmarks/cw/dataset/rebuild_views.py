"""Reproduce historical receiver windows using the original documented renderers."""

import argparse
import gzip
import hashlib
import importlib
import io
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

from scipy.io import wavfile

REVIEW = Path(__file__).resolve().parent.parent / "review/dec12"


def lines(path):
    with gzip.open(path, "rb") as f:
        yield from map(json.loads, f)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, data):
    path.write_bytes((json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


PRIOR = REVIEW.parent
IQ_ARCHIVE = PRIOR / "nov29/iq-preparation.tar.gz"
ARCHIVE_SHA = "72871231b2059baa7dbf632d2d6a7b8749e94a58f5dcfec8785e0feba184e113"


def work_nov(root):
    if sha(IQ_ARCHIVE) != ARCHIVE_SHA:
        raise ValueError("Changed historical code")
    stage = root / "nov29"
    stage.mkdir(parents=True, exist_ok=True)
    out = stage / "audio"
    out.mkdir(exist_ok=True)
    with tarfile.open(IQ_ARCHIVE) as t:
        for f in ["survey.py", "survey_fast.py", "channelize.py", "fft_bank.py"]:
            (stage / f).write_bytes(t.extractfile(f).read())
        trials = [json.loads(x) for x in t.extractfile("blind-manifest.jsonl")]
        records = t.extractfile("candidate-sha256.tsv").read().decode().splitlines()[1:]
        subset = {line.split()[0]: line.split()[2] for line in records}
        if len(trials) != len(subset) or len(trials) != 10476:
            raise ValueError("Incomplete November windows")
        slices = {
            x["slice"]: json.load(t.extractfile(x["slice"] + ".json"))
            for x in {t["slice"]: t for t in trials}.values()
        }
    sys.path.insert(0, str(stage.resolve()))
    channel = importlib.import_module("channelize")
    renderers = {
        "polyphase": importlib.import_module("survey").wav,
        "overlap-save": importlib.import_module("survey_fast").wav,
    }
    known = set()
    for key, recipe in sorted(slices.items()):
        file = Path("recordings") / recipe["source"]
        manifest = stage / (key + ".json")
        if not manifest.exists():
            channel.run(file)
        actual = read(manifest)
        if (
            actual["source_sha256"] != recipe["source_sha256"]
            or actual["source"] != recipe["source"]
            or actual["rate"] != recipe["rate"]
            or actual["center"] != recipe["center"]
            or abs(actual["gain"] / recipe["gain"] - 1) > 1e-5
        ):
            raise ValueError("Historical IQ source mismatch " + key)
        known.add(key)
    counts = Counter()
    worst_error = 0.0
    summary = []
    for j, t in enumerate(trials, 1):
        if t["slice"] not in known:
            raise ValueError("Missing slice")
        path = stage / (t["slice"] + ".json")
        spec = dict(lo=t["start"], hi=t["stop"], rf=t["rf_hz"], score=t["score"])
        fn = renderers[t["renderer"]]
        r = fn(path, spec, t["rank"], str(out))
        p = out / (t["id"] + ".wav")
        digest = sha(p)
        gain = abs(t["pcm_gain_counts_per_unit"] / r["pcm_gain_counts_per_unit"] - 1)
        if r["id"] != t["id"] or abs(r["tone_hz"] - t["tone_hz"]) > 0.001 or gain > 0.002:
            raise ValueError(f"Changed historical render {t['id']} {gain}")
        original = subset.pop(t["id"])
        same = original == digest
        worst_error = max(worst_error, gain)
        counts[str(same)] += 1
        summary.append(
            dict(
                id=t["id"],
                sha256=digest,
                original_sha256=original,
                same=same,
                gain_relative_error=gain,
            )
        )
        if j % 250 == 0:
            print(j, "gain", worst_error, dict(counts), flush=True)
    write(
        stage / "check.json",
        dict(archive=ARCHIVE_SHA, digests=summary, counts=counts, worst_error=worst_error),
    )
    print("November", len(summary), worst_error, counts)
    if counts["True"] != 10476 or subset:
        raise ValueError("November copies differ from the original renderers")


def work_dec(root):
    sys.path.insert(0, str(Path.cwd()))
    module = importlib.import_module("benchmarks.cw.review.dec06-20m.survey")
    stage = root / "dec06"
    stage.mkdir(parents=True, exist_ok=True)
    folder = PRIOR / "dec06-20m"
    trials = lines(folder / "hdsdr-first-passes.jsonl.gz")
    tuned = lines(folder / "hdsdr-retuned-reads.jsonl.gz")
    source = None
    counts = Counter()
    for group, rows in (("first", trials), ("retune", (x["trial"] for x in tuned))):
        for r in rows:
            if source is None:
                p = Path("recordings") / r["file"]
                source = sha(p)
                cap = module.Capture.open(p, mode="iq")
            if r.get("capture_sha256", source) != source:
                raise ValueError("Different original")
            path = stage / (r["id"] + ".wav")
            if not path.exists() or sha(path) != r["trial_sha256"]:
                data, _ = module.render(
                    cap,
                    r["start_s"],
                    r["end_s"],
                    r["offset_hz"],
                    r["tone_hz"],
                    r.get("filter_hz", 460),
                    0,
                    6 if group == "retune" else 4,
                    "butterworth",
                    r.get("gain"),
                )
                b = io.BytesIO()
                wavfile.write(b, 8000, data)
                raw = b.getvalue()
                if hashlib.sha256(raw).hexdigest() != r["trial_sha256"]:
                    raise ValueError("Changed trial " + r["id"])
                path.write_bytes(raw)
            counts[group] += 1
            if counts[group] % 250 == 0:
                print(counts, flush=True)
    print("December", counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path)
    p.add_argument("month", choices=["nov", "dec"])
    a = p.parse_args()
    (work_nov if a.month == "nov" else work_dec)(a.cache)
