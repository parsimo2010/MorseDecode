"""Reproduce the independently re-read sample and its exclusion manifest."""

import hashlib
import json
import random
import wave
from collections import Counter, defaultdict

from .coverage import read_line
from .publish import write
from .survey import ROOT, digest

SPOT = ROOT / "spot"
LEDGERS = {
    "e": "216df0c20375e9c035a908e0bde1a1aeec38e4057817e84281cfccbc9aeb0198",
    "f": "4d3446742501106de915886d9e5fbd7a6adc82ca78c497d5b5ff7e4a318c3e80",
}
REASONS = {
    "r12-456e1075c421c2ac9535": "The local unit is about 96 ms. The 686 ms gap resembles another 682 ms pause. Around this interval the longer separations are 905 to 956 ms. The shorter view favours a space but the longer view favours a letter gap.",
    "r12-fd54d81432226df6d946": "There is 525 ms off after the long pulse around 0.96 to 1.28 s. Possible weak intervening pulses and a variable letter gap prevent resolving the boundary.",
    "r12-f06d4f22547f82c06240": "A 700 Hz demodulation at two bandwidths shows energy at 766 to 859 ms and 910 to 1007 ms. The interval between them could be a fade inside one hold. The extra readers both hear two taps. The first key is unresolved.",
    "r12-64e25f55c1812972eaf0": "The 315 to 322 ms break is about 5.4 units. Nearby spacing spans extended letter gaps to separately keyed word gaps. Either classification remains possible.",
}


def category(c):
    m = c["measurements"]
    speed = m.get("character_wpm", 0)
    snr = m.get("snr_250hz_db", 1000)
    if m.get("element_jitter_pct", 0) >= 18:
        return "irregular"
    if 0 < speed < 10:
        return "slow"
    if speed >= 53:
        return "fast"
    if snr < 0:
        return "faint"
    if snr < 2:
        return "weak"
    if "stronger-neighbour" in c["conditions"]:
        return "neighbor"
    if snr > 12 and 12 < speed < 29:
        return "routine"


def draw(directory):
    groups = defaultdict(list)
    rng = random.Random(633790)
    for name in ("hdsdr", "historical"):
        path = directory / (name + "-catalog.jsonl.gz")
        if digest(path) != json.loads((directory / (name + "-lock.json")).read_bytes())["catalog"]:
            raise ValueError("Changed original catalog")
        for rec in read_line(path):
            if rec["channel"]["split"] != "train":
                continue
            for c in rec["clips"]:
                key = category(c)
                if key:
                    groups[key].append((name, c))
    for key in sorted(groups):
        for part, c in rng.sample(groups[key], 8):
            yield key, part, c


def review():
    copies = []
    for letter, code in LEDGERS.items():
        path = SPOT / (letter + ".jsonl")
        if digest(path) != code:
            raise ValueError("Changed blind copy")
        with path.open("rb") as f:
            groups = {r["id"]: r for r in map(json.loads, f)}
        if len(groups) != 56:
            raise ValueError("Incomplete review")
        copies.append(groups)
    truth = {}
    records = []
    withhold = []
    counts = Counter()
    for condition, part, c in draw(ROOT / "accepted"):
        path = ROOT.parents[1] / "audio" / (c["id"] + ".wav")
        with wave.open(str(path), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 8000):
                raise ValueError("Bad format")
            pcm = f.readframes(f.getnframes())
        if hashlib.sha256(pcm).hexdigest() != c["pcm_sha256"]:
            raise ValueError("Bad PCM")
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        e, f = (g.pop(ident) for g in copies)
        truth[ident] = dict(
            id=c["id"], condition=condition, measurements=c["measurements"], text=c["text"]
        )
        if c["text"] != e["text"] or c["text"] != f["text"]:
            reason = REASONS[c["id"]]
            label = "disputed"
        elif not (e["ok"] and f["ok"]):
            label = "uncertain"
            reason = "Both extra copies have the same proposed text as the reference. At least one reader flags ambiguity in the accompanying evidence."
        else:
            label = "confirmed"
            reason = "Both independent additional copies confirm all keyed symbols and spacing."
        counts[label] += 1
        if label != "confirmed":
            withhold.append(
                dict(id=c["id"], part=part, pcm_sha256=c["pcm_sha256"], text=c["text"], decision=label)
            )
        records.append(
            dict(
                id=c["id"],
                anonymous=ident,
                part=part,
                condition=condition,
                initial=c["text"],
                first=e["text"],
                second=f["text"],
                decision=label,
                reason=reason,
            )
        )
    key = hashlib.sha256(json.dumps(truth, sort_keys=True).encode()).hexdigest()
    if any(copies) or key != "c47530ecabfd0b7768bd5c206c2cb0741d685281dd96cadcd38a1398bce720cb":
        raise ValueError("Changed sample")
    write(SPOT / "audit.json", dict(seed=633790, ledgers=LEDGERS, key=key, counts=counts, clips=records))
    write(SPOT / "withhold.json", dict(audit=digest(SPOT / "audit.json"), clips=withhold))
    print(counts, len(withhold))


if __name__ == "__main__":
    review()
