"""Draw an independent anonymous recheck of the short supplementary HDSDR references."""

import argparse
import hashlib
import json
import random
import wave
from collections import Counter, defaultdict
from pathlib import Path

from .coverage import read_line
from .publish import write
from .spot_check import category
from .survey import ROOT, digest, save_wave

PART = "hdsdr-extra"
SEED = 115931
SPOT = ROOT / "spot2"
KEY = "bde959332aa98103698614885cae2a664ac2f6b44eb7def56dca4e130a511f0e"
LEDGERS = {
    "i": "afe67c24ad7fcffeebf719bc43335d5961621939457186b4cdb32f1d4239e47e",
    "j": "236b10bca15be7c76ba77fba0fcfa8320b2d2c1ec715814a76011a68d35b62a5",
}
EQUIVALENT = {
    "r12-1a71d0d7deba9fa28465": (
        "<AR> <BT>",
        "+ =",
        "Identical .-.-. and -...- with 560 to 570 ms off between them at an 80 ms dit. Both readers explicitly note the alternate spelling. Keep the established procedural sign notation.",
    )
}


def draw():
    paths = ROOT / "accepted"
    catalog = paths / (PART + "-catalog.jsonl.gz")
    if digest(catalog) != json.loads((paths / (PART + "-lock.json")).read_bytes())["catalog"]:
        raise ValueError("Changed supplementary catalog")
    selected = {r["id"] for r in json.loads((paths / (PART + "-screen.json")).read_bytes())["flags"]}
    rng = random.Random(SEED)
    groups = defaultdict(list)
    for r in read_line(catalog):
        ch = r["channel"]
        if ch["split"] != "train":
            continue
        for c in r["clips"]:
            label = category(c) or "general"
            if c["id"] in selected:
                label = "alternation-check"
                selected.remove(c["id"])
            elif ch["search"] == "transient":
                label = "intermittent"
            elif label == "general" and len(c["text"].replace(" ", "")) >= 5:
                label = "long"
            groups[label].append(c)
    if selected:
        raise ValueError("Flag outside training")
    n = 64
    for key in (
        "alternation-check",
        "intermittent",
        "irregular",
        "slow",
        "fast",
        "faint",
        "weak",
        "neighbor",
        "long",
        "routine",
        "general",
    ):
        count = (
            len(groups[key])
            if key in ("alternation-check", "intermittent")
            else min(7, len(groups[key]))
        )
        if key == "general":
            count = n
        for c in rng.sample(groups[key], count):
            yield key, c
        n -= count
    if n:
        raise ValueError("Missing spot checks")


def anonymous(dest):
    answer = {}
    if dest:
        dest.mkdir(parents=True, exist_ok=False)
    for label, c in draw():
        wav = ROOT.parents[1] / "audio" / (c["id"] + ".wav")
        with wave.open(str(wav), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 8000):
                raise ValueError("Unexpected format")
            raw = f.readframes(f.getnframes())
        if hashlib.sha256(raw).hexdigest() != c["pcm_sha256"]:
            raise ValueError("Wrong clip")
        ident = hashlib.sha256(b"8000/2/" + raw).hexdigest()
        if dest:
            save_wave(dest / (ident + ".wav"), raw)
        answer[ident] = dict(
            id=c["id"], text=c["text"], pcm_sha256=c["pcm_sha256"], condition=label, part=PART
        )
    if len(answer) != 64:
        raise ValueError("Wrong size")
    return answer


def review():
    key = anonymous(None)
    if hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest() != KEY:
        raise ValueError("Changed answer key")
    sample = json.loads((SPOT / "selection.json").read_bytes())
    if sample != dict(seed=SEED, part=PART, digest=KEY, ids=sorted(key)):
        raise ValueError("Changed sample")
    copies = []
    for letter, sha in LEDGERS.items():
        path = SPOT / (letter + ".jsonl")
        if digest(path) != sha:
            raise ValueError("Blind copy changed")
        rows = list(map(json.loads, path.read_bytes().splitlines()))
        if len(rows) != len(key) or {r["id"] for r in rows} != key.keys():
            raise ValueError("Incomplete independent copy")
        if any(
            type(r["ok"]) is not bool or not isinstance(r["text"], str) or not r["evidence"]
            for r in rows
        ):
            raise ValueError("Incomplete evidence")
        copies.append({r["id"]: r for r in rows})
    parent = ROOT / "spot/withhold.json"
    previous = json.loads(parent.read_bytes())
    if digest(parent.with_name("audit.json")) != previous["audit"]:
        raise ValueError("Changed first review")
    withheld = previous["clips"].copy()
    counts = Counter()
    records = []
    for ident, c in key.items():
        a, b = [d[ident] for d in copies]
        if c["id"] in EQUIVALENT:
            left, right, reason = EQUIVALENT[c["id"]]
            if (
                c["text"] != left
                or (a["text"], b["text"]) != (left, right)
                or not a["ok"]
                or not b["ok"]
            ):
                raise ValueError("Changed procedural sign evidence")
            outcome = "confirmed"
        elif a["text"] != c["text"] or b["text"] != c["text"]:
            raise ValueError("Unexpected disagreement")
        elif not (a["ok"] and b["ok"]):
            outcome = "uncertain"
            reason = "Same proposed text, but at least one reader flags an ambiguity."
        else:
            outcome = "confirmed"
            reason = "Both direct readers confirm the full text including spacing."
        if outcome != "confirmed":
            withheld.append(
                dict(id=c["id"], part=PART, pcm_sha256=c["pcm_sha256"], text=c["text"], decision=outcome)
            )
        counts[outcome] += 1
        records.append(
            dict(
                id=c["id"],
                anonymous=ident,
                part=PART,
                condition=c["condition"],
                initial=c["text"],
                first=a["text"],
                second=b["text"],
                decision=outcome,
                reason=reason,
            )
        )
    write(SPOT / "audit.json", dict(seed=SEED, ledgers=LEDGERS, key=KEY, counts=counts, clips=records))
    write(
        SPOT / "withhold.json",
        dict(audit=digest(SPOT / "audit.json"), previous=digest(parent), clips=withheld),
    )
    print(counts, "cumulative exclusions", len(withheld))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "dest", type=Path, nargs="?", help="Prepare an empty pack. Omit to audit completed reads."
    )
    args = parser.parse_args()
    if args.dest is None:
        review()
        raise SystemExit
    key = anonymous(args.dest)
    SPOT.mkdir(exist_ok=True)
    write(
        SPOT / "selection.json",
        dict(
            seed=SEED,
            part=PART,
            digest=hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest(),
            ids=sorted(key),
        ),
    )
    print(len(key))
