"""Check two sealed independent readings of each challenged training event."""

import gzip
import json
import re
from collections import Counter

from .publish import write
from .survey import ROOT, digest

BASE = ROOT / "boundaries"
PACKS = {
    "cedar": ("6c0b602387554dc97c88fde2ea0d584375f9ae8edafd9275fcd96bc683900942", "ga", "gb"),
    "willow": ("fffc03cf5d8f5b09374a2a5089f2a508e09837e5027c54df17caf1b1e2d55913", "gc", "gd"),
}
SEALED = {
    "ga": "57caa3204220e0ff1edda345803c90b9f8811d96164dea0ce0f4253567613258",
    "gb": "d2df4cc08bbd7f47e9f07aae9ca79f5e8c8b5d953ca4d9247c096a59158c96c6",
    "gc": "8c7a1e291052deb59d9a3efacc56611cec14b549cf2c14c651754f7d45611f5e",
    "gd": "e4dd947dae11ba6a5772b0381bdf33a002bed359928b3facbdd6e0d5fa3b4f22",
}


def verify(path, sha):
    if digest(path) != sha:
        raise ValueError(f"Changed evidence in {path.name}")
    return path


def ledger(name, ids):
    f = verify(BASE / (name + ".jsonl"), SEALED[name])
    rows = [json.loads(line) for line in f.read_bytes().splitlines()]
    result = {r["id"]: r for r in rows}
    if len(rows) != len(ids) or result.keys() != ids or any(not r["evidence"] for r in rows):
        raise ValueError("Missing or repeated answer")
    return result


def proposals(parts, groups):
    """Load the original chart, clock and placement of these labels."""
    found = {}
    for part, sha in parts.items():
        folder = ROOT / "accepted"

        def records(kind, lock):
            path = verify(folder / f"{part}-{kind}.jsonl.gz", lock[kind])
            with gzip.open(path) as f:
                yield from map(json.loads, f)

        path = verify(folder / f"{part}-lock.json", sha)
        lock = json.loads(path.read_bytes())
        channels = {}
        for row in records("catalog", lock):
            for c in row["clips"]:
                if c["id"] in groups:
                    if c["id"] in channels or row["channel"]["split"] != "train":
                        raise ValueError("Unexpected assignment")
                    channels[c["id"]] = c, row["channel"]
        if channels:
            for e in records("evidence", lock):
                key = e["id"]
                if key in channels:
                    c, ch = channels.pop(key)
                    if key in found or not e["guide"]["relative"] or e["pcm_sha256"] != c["pcm_sha256"]:
                        raise ValueError("Bad timing evidence")
                    found[key] = part, c, ch, e["guide"]
            if channels:
                raise ValueError("Missing timing evidence")
    if found.keys() != groups:
        raise ValueError("Missing challenge")
    return found


def expected(task, clip, channel, guide):
    """Match to the same receiver, symbol ordinal and measured pulse ends."""
    a, b = task["earlier"], task["second"]
    i = b["offset"]
    edges = guide["edges"]
    origin = channel["bounds_48k"][0] / 48000 + clip["start_frame"] / 8000
    symbols = re.findall(r"<[A-Z]+>|.", clip["text"])
    positions = [j for j, s in enumerate(symbols) if s != " "]

    def pattern(k):
        return "".join(m[2] for m in edges[k])

    if not (
        a["source"] == b["source"] == channel["capture_sha256"]
        and task["view"] == channel["review_id"]
        and a["stream"] == b["stream"] == channel["stream"]
        and b["group"] == clip["id"]
        and b["hz"] == channel["offset_hz"] + guide["pitch"] - 700
        and len(positions) == len(edges)
        and 0 <= i < len(edges)
        and b["code"] == pattern(i)
        and b["space"] == bool(i and positions[i] > positions[i - 1] + 1)
        and abs(a["hz"] - b["hz"]) <= 18
        and b["first"] == origin + edges[i][0][0]
        and b["stop"] == origin + edges[i][-1][1]
        and max(abs(a[k] - b[k]) for k in ("first", "stop")) <= 0.07
    ):
        raise ValueError("Changed source, pitch, clock or symbol")
    if task["kind"] == "gap" and i and a["code"] == b["code"] and a["space"] != b["space"]:
        center = (origin + edges[i - 1][-1][1] + b["first"]) / 2
        answer = dict(left=pattern(i - 1), right=b["code"], decision="space" if b["space"] else "join")
    elif task["kind"] == "pulse" and a["code"] != b["code"]:
        center = (max(a["first"], b["first"]) + min(a["stop"], b["stop"])) / 2
        answer = dict(code=b["code"], decision="pulse")
    else:
        raise ValueError("No disagreement")
    first, last = channel["bounds_48k"]
    mid = round(8000 * (center - first / 48000))
    if task["center"] != mid or task["radius"] != min(32000, mid, round((last - first) / 6) - mid):
        raise ValueError("Changed challenge center")
    return answer


def judge(kind, answer, readings):
    if len(readings) != 2 or any(r["kind"] != kind or r["ok"] is not True for r in readings):
        return "uncertain"
    if not all(r[k] == v for k, v in answer.items() for r in readings):
        return "disputed"
    return "supported"


def recompute():
    audit, omit, stats = [], {}, {}
    for name, (sha, x, y) in PACKS.items():
        lock = json.loads(verify(BASE / f"{name}-lock.json", sha).read_bytes())
        prior = json.loads(verify(ROOT / "spot13/withhold.json", lock["withhold"]).read_bytes())
        tasks = json.loads(verify(BASE / f"{name}-key.json", lock["sha256"]).read_bytes())
        ids = {k["id"] for k in tasks}
        groups = {t["second"]["group"] for t in tasks}
        if (
            len(ids) != len(tasks)
            or len(ids) != lock["count"]
            or groups & {c["id"] for c in prior["clips"]}
        ):
            raise ValueError("Duplicate or previously withheld challenge")
        copies = [ledger(w, ids) for w in (x, y)]
        entries = proposals(lock["parts"], groups)
        counts = Counter()
        dropped = set()
        for t in tasks:
            key = t["second"]["group"]
            part, c, ch, guide = entries[key]
            answer = expected(t, c, ch, guide)
            vote = judge(t["kind"], answer, [r[t["id"]] for r in copies])
            counts[vote] += 1
            audit.append(dict(id=t["id"], clip=key, expected=answer, decision=vote, pack=name))
            if vote != "supported":
                dropped.add(key)
                omit[key] = dict(
                    id=key, pcm_sha256=c["pcm_sha256"], text=c["text"], part=part, decision="disputed"
                )
        stats[name] = dict(counts=counts, unique=len(groups), withheld=len(dropped))
    return dict(readers=SEALED, stats=stats, events=audit, clips=[omit[k] for k in sorted(omit)])


if __name__ == "__main__":
    result = recompute()
    write(BASE / "audit.json", result)
    print(result["stats"])
