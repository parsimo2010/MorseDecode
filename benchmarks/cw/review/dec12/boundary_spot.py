"""Adjudicate newly discovered conflicts with earlier off-air training annotations.

Only confident literal corroboration on both anonymous ledgers can preserve
the survey reading. Keep the full unfiltered data and the earlier annotations.
"""

import json
import re
from collections import Counter, defaultdict

from .coverage import read_line
from .publish import write
from .survey import ROOT, digest

SPOT = ROOT / "spot3"
LOCK = {
    "k": "4eb18c8641fdde4a86416f492da8bb203ba828f21d9355e1a5442693282b6f2d",
    "l": "41cfecc4eaec15ad75879de80c7536bd94a6a9dd0219aad2e3e110216f446093",
}
KEY = "b475d1f55611cdbaad59fc37aa197254421e28dab16c29f3082c29964939f050"


def adjudicate(task, pair, codes):
    obs = task["second"]
    i = obs["offset"]
    if codes[i] != obs["code"]:
        raise ValueError("The survey key changed")
    if task["kind"] == "pulse":
        target = ("inside", "", "", codes[i])
        if obs["code"] == task["earlier"]["code"]:
            raise ValueError("Expected different key patterns")
    elif task["kind"] == "gap":
        if i <= 0 or task["earlier"]["space"] == obs["space"]:
            raise ValueError("Expected a disputed internal gap")
        target = ("word" if obs["space"] else "letter", codes[i - 1], codes[i], "")
    else:
        raise ValueError("Unknown question")
    if len(pair) != 2 or not all(r["evidence"].strip() for r in pair):
        raise ValueError("Missing physical evidence")
    if any(r["ok"] is not True for r in pair):
        return "uncertain"
    if all((r["kind"], r["left"], r["right"], r["inside"]) == target for r in pair):
        return "confirmed"
    return "conflict"


def channels(lock, targets):
    found = {}
    for part, stamp in lock["parts"].items():
        base = ROOT / "accepted"
        path = base / (part + "-lock.json")
        if digest(path) != stamp:
            raise ValueError("Reviewed lock changed")
        hashes = json.loads(path.read_bytes())
        path = base / (part + "-catalog.jsonl.gz")
        evidence = base / (part + "-evidence.jsonl.gz")
        if digest(path) != hashes["catalog"] or digest(evidence) != hashes["evidence"]:
            raise ValueError("Changed input")
        subset = {}
        for r in read_line(path):
            for c in r["clips"]:
                if c["id"] in targets:
                    if r["channel"]["split"] != "train" or c["id"] in subset:
                        raise ValueError("Only unique training inputs are eligible")
                    subset[c["id"]] = c
        for e in read_line(evidence):
            name = e["id"]
            if name in subset:
                c = subset.pop(name)
                if e["pcm_sha256"] != c["pcm_sha256"] or name in found:
                    raise ValueError("Audio mismatch")
                codes = ["".join(m[2] for m in group) for group in e["guide"]["edges"]]
                pos = [i for i, s in enumerate(re.findall(r"<[A-Z]+>|.", c["text"])) if s != " "]
                if len(pos) != len(codes):
                    raise ValueError("Key count mismatch")
                spaces = [False] + [j > i + 1 for i, j in zip(pos, pos[1:])]
                found[name] = part, c, codes, spaces
        if subset:
            raise ValueError("Missing evidence")
    if set(found) != targets:
        raise ValueError("Missing clip")
    return found


def review(spot=SPOT, previous="spot2", ledgers=LOCK, key=KEY):
    parent = ROOT / previous / "withhold.json"
    lock = json.loads((spot / "lock.json").read_bytes())
    if (
        digest(parent) != lock["withhold"]
        or digest(spot / "key.json") != lock["sha256"]
        or key != lock["sha256"]
    ):
        raise ValueError("Changed population")
    tasks = json.loads((spot / "key.json").read_bytes())
    ids = {r["id"] for r in tasks}
    if not len(ids) == len(tasks) == lock["count"]:
        raise ValueError("Reused anonymous cut")
    copies = []
    for letter, sha in ledgers.items():
        path = spot / (letter + ".jsonl")
        if digest(path) != sha:
            raise ValueError("Frozen reader ledger changed")
        rows = list(map(json.loads, path.read_bytes().splitlines()))
        by_id = {r["id"]: r for r in rows}
        if len(rows) != len(tasks) or set(by_id) != ids:
            raise ValueError("Incomplete ledger")
        copies.append(by_id)
    bank = channels(lock, {j["second"]["group"] for j in tasks})
    counts = Counter()
    groups = defaultdict(list)
    records = []
    for j in tasks:
        obs = j["second"]
        part, _, codes, spaces = bank[obs["group"]]
        if spaces[obs["offset"]] != obs["space"]:
            raise ValueError("Incorrect gap")
        verdict = adjudicate(j, [p[j["id"]] for p in copies], codes)
        counts[j["kind"] + "-" + verdict] += 1
        groups[obs["group"]].append(verdict)
        records.append(dict(id=obs["group"], part=part, anonymous=j["id"], decision=verdict))
    withheld = json.loads(parent.read_bytes())["clips"]
    for name, verdicts in sorted(groups.items()):
        if set(verdicts) == {"confirmed"}:
            continue
        part, c, _, _ = bank[name]
        withheld.append(
            dict(
                id=name,
                part=part,
                pcm_sha256=c["pcm_sha256"],
                text=c["text"],
                decision="conflict" if "conflict" in verdicts else "uncertain",
            )
        )
    if len(withheld) != len({c["id"] for c in withheld}):
        raise ValueError("Repeated exclusion")
    write(spot / "audit.json", dict(key=key, ledgers=ledgers, counts=counts, clips=records))
    write(
        spot / "withhold.json",
        dict(audit=digest(spot / "audit.json"), previous=digest(parent), clips=withheld),
    )
    print(counts, len(groups), "cumulative exclusions", len(withheld))


if __name__ == "__main__":
    review()
