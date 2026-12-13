"""Recheck every upstream byte identity, survey master and historical listening render locally."""

import argparse
import hashlib
import tempfile
import wave
from pathlib import Path

from pack_sources import upstream
from pack_windows import REVIEW, read, write
from reconstruct import check, playback, sessions, sha, survey_source


def audit(cw, out, cache, pick=None):
    registry = read(REVIEW / "external-captures.json")
    providers = upstream(cw)
    archives = {e["id"]: e for e in read(cw / "benchmarks/greedy-field/sources.json")}
    entries = {}
    for r in registry:
        name = r["event"]
        kind = r["family"]
        if pick and name not in pick and kind not in pick:
            continue
        item = providers[kind, name]
        item.setdefault("sha256", r["original_sha256"])
        r.update(upstream=item, source_id=r["sha256"], group="external", distributed=False)
        if kind == "archive":
            w = cw / "runs/strict-field/blind" / (archives[name]["blind_id"] + ".wav")
            with wave.open(str(w)) as f:
                raw = f.readframes(f.getnframes())
                if f.getnframes() != archives[name]["review_frames"]:
                    raise ValueError("Changed archive duration")
            r.update(
                archive_pcm_sha256=hashlib.sha256(raw).hexdigest(),
                archive_blind_sha256=sha(w),
                archive_blind_id=archives[name]["blind_id"],
            )
            if not r["archive_pcm_sha256"].startswith(r["archive_blind_id"]):
                raise ValueError("Archive ledger changed")
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            d = Path(tmp)
            path = cw
            if item.get("member"):
                path = (cw / r["original_path"]).parent / item["url"].split("/")[-1]
            src = playback(r, path, d, None)
            master = survey_source(r, src, d / "verified.wav")
            check(master, r["source_id"])
            total = sessions(out, r, src, d / "restored", True)
        print(kind, name, r["frames"], total, flush=True)
        entries[name] = dict(
            event=name,
            master=r["source_id"],
            provider=item,
            views=total,
            **{k: v for k, v in r.items() if k.startswith("archive_")},
        )
    if not pick:
        if len(entries) != 41:
            raise ValueError("Incomplete providers")
        write(out / "manifests/reconstruction.json", entries)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cw", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("cache", type=Path)
    p.add_argument("pick", nargs="*")
    a = p.parse_args()
    audit(a.cw, a.out, a.cache, a.pick)
