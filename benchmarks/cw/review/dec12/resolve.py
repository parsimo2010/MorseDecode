"""Resolve duplicate receiver views and historic coverage on the original recording clock."""

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
import zlib
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from .adjudicate import open_db
from .consensus import end, start, text
from .coverage import compressed, read_line, write_line
from .pair_reads import PACKS
from .survey import AUDIO, RATE, ROOT, digest

PINNED = "646bd6852ede29229e07a4f3c5b8640eadde5bb608c566dc8402c8ae7a5cded7"
HDSDR = ("primary", "deep", "transient", "burst")


def load_json(path):
    return json.loads(path.read_bytes())


def folder(work, pack):
    return work if pack == "primary" else work / pack


def registry(work, pack):
    path = ROOT / "captures.json" if pack in HDSDR else work / pack / "captures.json"
    return {c["sha256"]: c for c in load_json(path)}


def history(path):
    """Map prior receiver clips, including direct mono files. Do not load old text as a voting source."""
    table = defaultdict(list)
    if digest(path) != PINNED:
        raise ValueError("Expected the pinned pre-survey MorseDecode catalog")
    for r in load_json(path)["recordings"]:
        ch = r.get("channel", {})
        src = ch.get("capture_sha256", r["sha256"])
        origin = ch.get("render_start_capture_seconds", 0)
        hz = ch.get("offset_hz")
        if hz is None and ch:
            hz = ch["rf_hz"] - ch["capture_center_hz"]
        for clip in r["clips"]:
            tone = clip.get("measurements", {}).get("tone_hz")
            center = hz
            if tone is not None and hz is None:
                center = tone
            elif ch and tone:
                # Tuning is the center of the old passband. Even a perfect
                # receiver can have been tuned tens of Hz off a known signal.
                center += tone - ch["tone_hz"]
            table[src].append(
                dict(
                    t0=origin + clip["start_frame"] / r["sample_rate"],
                    t1=origin + clip["end_frame"] / r["sample_rate"],
                    hz=center,
                    id=clip["id"],
                    pattern=None,
                )
            )
    return table


def index_groups(db, work, pack, stats, supplementary=False, faint=False, timing=False):
    """Join the blind decisions to physical locations after the reader locks exist."""
    directory = folder(work, pack)
    if sum((supplementary, faint, timing)) > 1:
        raise ValueError("Select a single sealed reader pair")
    pair = "op" if timing else "gh" if faint else ""
    lock = ROOT / (pack + ("-" + pair if pair else "") + "-read-lock.json")
    stem = "timing" if timing else "faint" if faint else "corroborated" if supplementary else "decisions"
    decisions = directory / (stem + ".jsonl.gz")
    report = load_json(directory / (stem + ".json"))
    if report["reader_lock"] != digest(lock) or report["ledger_sha256"] != digest(decisions):
        raise ValueError("Unsealed observations or decisions")
    stats[pack] = dict(reader_lock=digest(lock), ledger=report["ledger_sha256"])
    if pair:
        rule = report.get("calibration", stem)
        if rule != stem and not (timing and rule == "timing-expanded"):
            raise ValueError("Unknown review calibration")
        if (
            report["model"] != digest(ROOT / (rule + "-veto.json"))
            or report["test"] != digest(ROOT / (rule + "-check.json"))
            or report["input_ledger"] != digest(directory / (stem + "-proposed.jsonl.gz"))
        ):
            raise ValueError("Changed reader calibration or original decisions")
        stats[pack].update(veto=report["model"], readers=pair)
    if supplementary:
        additional = digest(ROOT / (pack + "-cd-read-lock.json"))
        if report["extra_lock"] != additional:
            raise ValueError("Changed additional readings")
        stats[pack]["extra_lock"] = additional
        if (
            report["model"] != digest(ROOT / "veto.json")
            or report["test"] != digest(ROOT / "veto-check.json")
            or report["input_ledger"] != digest(directory / "supplement.jsonl.gz")
        ):
            raise ValueError("Changed veto or provisional decisions")
        stats[pack]["veto"] = report["model"]
    count = Counter()
    with closing(open_db(directory / "index.sqlite3")) as mapping:
        mapping.row_factory = sqlite3.Row
        for row in read_line(decisions):
            count["windows"] += 1
            if not row["agreed"]:
                continue
            channels = mapping.execute("SELECT * FROM channels WHERE id=?", (row["id"],)).fetchall()
            if not channels:
                raise ValueError("Missing approved signal")
            for entry in channels:
                c = dict(entry)
                c.setdefault("search", pack)
                c.setdefault("stream", 0)
                c.setdefault("center", 0)
                c["pack"] = pack
                if supplementary:
                    c["supplement"] = True
                if pair:
                    c[stem] = True
                c["tuning"] = c["center"] + c["k"] / c["n"]
                for i, group in enumerate(row["agreed"]):
                    keys = group["keys"]
                    key = f"{pack}/{row['id']}/{i}/{c['stream']}/{c['first']}/{c['center']}/{c['k']}"
                    if supplementary:
                        key = key + "/supplement/" + group["readers"]
                    if pair:
                        if group["readers"] != pair:
                            raise ValueError("Changed independent reading")
                        key = key + "/" + stem + "/" + pair
                    datum = dict(ref=key, channel=c, group=group)
                    t0 = c["first"] / RATE + start(keys[0])
                    t1 = c["first"] / RATE + end(keys[-1])
                    if not c["first"] / RATE <= t0 < t1 <= c["stop"] / RATE:
                        raise ValueError("Invalid clock in review")
                    db.execute(
                        "INSERT INTO witnesses VALUES (?,?,?,?)",
                        (
                            c["source"],
                            t0,
                            t1,
                            zlib.compress(json.dumps(datum, separators=(",", ":")).encode(), 1),
                        ),
                    )
                    count["observations"] += 1
                    count["keys"] += len(keys)
    if count["windows"] != report["totals"]["windows"]:
        raise ValueError("Missing decisions")
    stats[pack].update(count)
    db.commit()


def stamps(trial):
    c = trial["channel"]
    origin = c["first"] / RATE
    return [
        dict(
            t0=origin + start(k),
            t1=origin + end(k),
            hz=c["tuning"] + k["hz"] - 700,
            pattern=k["pattern"],
            id=trial["ref"],
            index=i,
        )
        for i, k in enumerate(trial["group"]["keys"])
    ]


def quality(trial):
    """Favor complete contextual evidence, centered keying and low uncertainty."""
    c, g = trial["channel"], trial["group"]
    keys, s = g["keys"], g["stats"]
    edge = min(start(keys[0]), (c["stop"] - c["first"]) / RATE - end(keys[-1]))
    error = statistics.median(k["delta"] / k["unit"] for k in keys)
    value = (
        4.5 * math.log1p(min(len(keys), 64))
        + 0.32 * min(s["contrast_db"], 20)
        + 0.21 * min(s["carrier_peak_db"], 30)
        + 2.1 * s["troughs"]
        + 1.1 * s["on_fraction"]
        + 1.5 * min(0.6, edge)
        - 6.0 * error
        - 0.32 * abs(s["tone"] - 700)
        - 0.45 * s["phase_hz"]
    )
    return round(value, 6)


class Timeline:
    """An interval index on all simultaneous receiver channels of the same original."""

    def __init__(self, prior):
        self.rows = defaultdict(list)
        for item in prior:
            self.insert(item)

    def insert(self, item):
        for sec in range(math.floor(item["t0"]), math.floor(item["t1"]) + 1):
            self.rows[sec].append(item)

    def simultaneous(self, point):
        seen = set()
        for sec in range(math.floor(point["t0"]), math.floor(point["t1"]) + 1):
            for other in self.rows.get(sec, ()):
                if id(other) in seen:
                    continue
                overlap = min(other["t1"], point["t1"]) - max(other["t0"], point["t0"])
                if overlap < 0.008:
                    continue
                seen.add(id(other))
                yield other

    def exclusions(self, points):
        """Identify direct overlaps and keying images with matching pulse trains."""
        suppressed = {}
        remote = defaultdict(list)
        for i, p in enumerate(points):
            for q in self.simultaneous(p):
                delta = None if q["hz"] is None else p["hz"] - q["hz"]
                if delta is None or abs(delta) <= 18:
                    if q["pattern"] is None:
                        action = "prior-interval" if delta is not None else "prior-unknown-pitch"
                    elif (
                        q["pattern"] == p["pattern"]
                        and max(abs(p[k] - q[k]) for k in ("t0", "t1")) <= 0.036
                    ):
                        action = "repeat"
                    else:
                        action = "contested-overlap"
                    suppressed[i] = [action, q["id"], q.get("index")]
                    break
                if q["pattern"] == p["pattern"] and max(abs(p[k] - q[k]) for k in ("t0", "t1")) <= 0.020:
                    remote[q["id"]].append((i, q["index"], delta))
        for ref, entries in remote.items():
            # Overlapping windows, IQ images, harmonics, opposite stereo paths and
            # receiver sidebands may carry identical keying at very different pitches.
            by_index = {i: (j, delta) for i, j, delta in entries}
            for block in consecutive(sorted(by_index)):
                if len(block) < 2 or sum(len(points[i]["pattern"]) for i in block) < 7:
                    continue
                values = [by_index[i][1] for i in block]
                if max(values) - min(values) > 12:
                    continue
                for i in block:
                    suppressed.setdefault(i, ["simultaneous-image", ref, by_index[i][0]])
        return suppressed


def consecutive(indices):
    group = []
    for i in indices:
        if group and group[-1] + 1 != i:
            yield group
            group = []
        group.append(i)
    if group:
        yield group


def fragments(keys, indices, limit=14.3):
    """Split long copy in a measured word gap where possible. Preserve complete letters."""
    for group in consecutive(indices):
        while group:
            if end(keys[group[-1]]) - start(keys[group[0]]) <= limit:
                yield group
                break
            options = [
                i
                for i in range(2, len(group) - 1)
                if end(keys[group[i - 1]]) - start(keys[group[0]]) <= limit
            ]
            if not options:
                # A pair of extremely slow symbols may exceed the preferred duration.
                pivot = 2 if len(group) >= 4 else len(group)
            else:
                pivot = max(
                    options,
                    key=lambda i: (
                        (keys[group[i - 1]]["space"] and i >= 0.50 * options[-1]),
                        i,
                    ),
                )
            yield group[:pivot]
            group = group[pivot:]


def crop(keys, indices, frames):
    left, right = indices[0], indices[-1]
    a, b = start(keys[left]), end(keys[right])
    # Never extend through another known mark. At interrupted edges
    # leave less than half a local inter-letter gap.
    before = min(0.177, keys[left]["unit"] * 1.02)
    after = min(0.207, keys[right]["unit"] * 1.05)
    if left:
        before = min(before, 0.5 * (a - end(keys[left - 1])))
    if right + 1 < len(keys):
        after = min(after, 0.5 * (start(keys[right + 1]) - b))
    return max(0, round((a - before) * AUDIO)), min(frames, round((b + after) * AUDIO))


def ambiguous_boundaries(keys):
    """Abstain when even jointly classified gaps sit between a sender's two modes.

    Treat a repeated sender-specific rhythm as evidence. Do not insert or remove
    a space based on word patterns, spelling or the source identity.
    """
    values = [(start(b) - end(a)) / (0.5 * (a["unit"] + b["unit"])) for a, b in zip(keys, keys[1:])]
    for i, gap in enumerate(values):
        if not 3.6 <= gap <= 7.0:
            continue
        support = [[], []]
        for j in range(max(i - 10, 0), min(i + 11, len(values))):
            if i == j or keys[j]["gap"] != "joint" or abs(start(keys[j]) - start(keys[i])) > 10:
                continue
            if 1.5 <= values[j] <= 17:
                support[int(keys[j]["space"])].append(values[j])
        category = int(keys[i]["space"])
        if any(abs(v - gap) < 0.39 for v in support[category]):
            continue
        letter = statistics.median(support[0]) if len(support[0]) >= 2 else 3.0
        word = statistics.median(support[1]) if len(support[1]) >= 1 else max(7.0, 2 * letter)
        if letter < 2 or word / letter < 1.55:
            continue
        pos = (gap - letter) / (word - letter)
        if 0.39 <= pos <= 0.61 and letter * 1.24 < gap < word * 0.86:
            yield i, [round(x, 3) for x in (gap, letter, word)]


def split_gaps(indices, ambiguous):
    part = []
    for i in indices:
        part.append(i)
        if i in ambiguous:
            yield part
            part = []
    if part:
        yield part


def review_group(trial, timeline, out, journal, totals):
    c, g, ident = trial["channel"], trial["group"], trial["ref"]
    points = stamps(trial)
    keys = g["keys"]
    excluded = timeline.exclusions(points)
    items = []
    indices = [i for i in range(len(keys)) if i not in excluded]
    gaps = dict(ambiguous_boundaries(keys))
    for chunk in (s for p in split_gaps(indices, gaps) for s in fragments(keys, p)):
        block = [keys[i] for i in chunk]
        pulse_count = sum(len(k["pattern"]) for k in block)
        if len(block) < 2 or pulse_count < 4:
            for i in chunk:
                excluded[i] = ["isolated-after-split", None, None]
            continue
        a, b = crop(keys, chunk, (c["stop"] - c["first"]) // 6)
        if a >= b:
            raise ValueError("Empty interval")
        key = f"{ident}/{chunk[0]}/{chunk[-1]}"
        clip = "r12-" + hashlib.sha256(key.encode()).hexdigest()[:20]
        item = dict(
            id=clip,
            witness=ident,
            channel=c,
            first=chunk[0],
            last=chunk[-1],
            bounds=[a, b],
            keys=block,
            text=text(block),
            stats=g["stats"],
        )
        if "readers" in g:
            item.update(
                readers=g["readers"],
                proposal=g["proposal"],
                witnesses=[g["witnesses"][j] for j in chunk],
                confidence=[g["confidence"][j] for j in chunk],
                unfiltered_group=g["unfiltered_group"],
            )
        write_line(out, item)
        items.append([clip, chunk[0], chunk[-1]])
        for i in chunk:
            timeline.insert(points[i])
        totals["accepted_keys"] += len(chunk)
        totals["clips"] += 1
        totals["frames"] += b - a
        totals["characters"] += len(item["text"])
    totals["reviewed_keys"] += len(keys)
    totals.update(r[0] for r in excluded.values())
    write_line(
        journal,
        dict(ref=ident, rating=quality(trial), selected=items, omitted=excluded, uncertain_gaps=gaps),
    )


def index_prior(db, folders):
    """Track exact earlier key extents even when the new reads share an anonymous WAV."""
    db.execute("DROP TABLE IF EXISTS earlier")
    db.execute("CREATE TABLE earlier(source text,payload blob)")
    hashes = []
    for directory in folders:
        summary = load_json(directory / "summary.json")
        ledger = directory / "choices.jsonl.gz"
        if digest(ledger) != summary["choices"]:
            raise ValueError("Changed prior selection ledger")
        hashes.append(summary["choices"])
        for row in read_line(ledger):
            trial = dict(ref=row["id"], channel=row["channel"], group=row)
            db.execute(
                "INSERT INTO earlier VALUES (?,?)",
                (row["channel"]["source"], zlib.compress(json.dumps(stamps(trial)).encode(), 1)),
            )
    db.execute("CREATE INDEX earlier_sources ON earlier(source)")
    db.commit()
    return hashes


def select(db, work, out, previous, prior=False):
    counts = defaultdict(Counter)
    with compressed(out / "choices.jsonl.gz") as dst, compressed(out / "overlaps.jsonl.gz") as record:
        for (source,) in db.execute("SELECT DISTINCT source FROM witnesses ORDER BY source"):
            # Process one source at a time. Sort by physical confidence and duration
            # globally so the center of a window can win over a cropped edge.
            timeline = Timeline(previous.get(source, ()))
            if prior:
                for (data,) in db.execute("SELECT payload FROM earlier WHERE source=?", (source,)):
                    for item in json.loads(zlib.decompress(data)):
                        timeline.insert(item)
            ratings = []
            for rowid, payload in db.execute(
                "SELECT rowid,payload FROM witnesses WHERE source=?", (source,)
            ):
                trial = json.loads(zlib.decompress(payload))
                ratings.append((-quality(trial), trial["ref"], rowid))
            for _, _, rowid in sorted(ratings):
                (data,) = db.execute("SELECT payload FROM witnesses WHERE rowid=?", (rowid,)).fetchone()
                trial = json.loads(zlib.decompress(data))
                review_group(trial, timeline, dst, record, counts[trial["channel"]["split"]])
            print(source[:10], len(ratings), sum(x["clips"] for x in counts.values()), flush=True)
    for row in counts.values():
        if row["reviewed_keys"] != sum(
            v for k, v in row.items() if k not in ("frames", "characters", "reviewed_keys", "clips")
        ):
            raise ValueError("Some keys have no disposition")
    return dict(counts)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--packs", nargs="+", required=True, choices=PACKS)
    p.add_argument("--previous", type=Path, required=True)
    extra = p.add_mutually_exclusive_group()
    extra.add_argument("--supplement", action="store_true")
    extra.add_argument("--faint", action="store_true")
    extra.add_argument("--timing", action="store_true")
    p.add_argument("--exclude", nargs="+", type=Path, default=[])
    args = p.parse_args()
    if (args.supplement or args.faint or args.timing) and not args.exclude:
        p.error("Include all overlapping prior selection ledgers with --exclude")
    args.out.mkdir(exist_ok=True, parents=True)
    reports = {}
    with closing(sqlite3.connect(args.out / "witnesses.sqlite3")) as db:
        db.execute("PRAGMA cache_size=-200000")
        db.execute("DROP TABLE IF EXISTS witnesses")
        db.execute("CREATE TABLE witnesses(source text, t0 real, t1 real, payload blob)")
        for pack in args.packs:
            index_groups(db, args.work, pack, reports, args.supplement, args.faint, args.timing)
        db.execute("CREATE INDEX origin ON witnesses(source)")
        db.commit()
        prior = index_prior(db, args.exclude)
        stats = select(db, args.work, args.out, history(args.previous), prior)
    report = dict(
        catalog=digest(args.previous),
        exclusions=prior,
        observations=reports,
        decisions=stats,
        choices=digest(args.out / "choices.jsonl.gz"),
        overlaps=digest(args.out / "overlaps.jsonl.gz"),
    )
    (args.out / "summary.json").write_bytes(
        (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    )
    print(stats)


if __name__ == "__main__":
    main()
