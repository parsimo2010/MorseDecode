"""Verify the extra timing confirmation before publishing and resolving any expanded copy.

The original resolution module belongs to the locked calibration procedure.
Run it only after verifying the supplementary report and released evidence.
"""

import argparse
from pathlib import Path

from . import resolve, timing_confirm
from .evidence_package import check
from .resolve import folder, load_json
from .survey import ROOT, digest

CONFIRMATION = "cbbc95599b4d3561eace5718b2f15d1611c2ecff3cdc4e5cca5f07e0caff2ca6"


def check_report(obj):
    if obj["calibration"] != "timing-expanded":
        raise ValueError("Expected the independently confirmed timing calibration")
    check(timing_confirm.TEST, CONFIRMATION)
    spec = timing_confirm.verified_model(timing_confirm.MODEL, timing_confirm.TEST)
    reference = load_json(timing_confirm.TEST)
    if (
        not reference["passed"]
        or obj.get("confirmation") != CONFIRMATION
        or (obj["limit"], obj["gap_limit"]) != spec["point"]
        or obj["test"] != reference["previous"]
        or obj["model"] != reference["veto"]
    ):
        raise ValueError("Updated limits or evidence differ from confirmation")


def check_pack(work, pack):
    base = folder(work, pack)
    manifest = load_json(ROOT / (pack + "-op-evidence.json"))
    members = {}
    for record in manifest["parts"]:
        if members.keys() & record["members"].keys():
            raise ValueError("Ambiguous evidence package")
        members.update(record["members"])
    lock = ROOT / (pack + "-op-read-lock.json")
    check(lock, members[lock.name])
    for name in ("timing", "timing-proposed"):
        for suffix in (".json", ".jsonl.gz"):
            path = base / (name + suffix)
            check(path, members[path.name])
    report = load_json(base / "timing.json")
    check_report(report)
    if (
        report["name"] != pack
        or report["reader_lock"] != digest(lock)
        or report["items"] != load_json(lock)["channels"]
        or report["totals"]["windows"] != report["items"]
    ):
        raise ValueError("Incomplete timing review")


def main():
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--packs", nargs="+", required=True)
    p.add_argument("--timing", action="store_true", required=True)
    args, _ = p.parse_known_args()
    if len(args.packs) != len(set(args.packs)):
        p.error("Repeated pack")
    for pack in args.packs:
        check_pack(args.work, pack)
    resolve.main()


if __name__ == "__main__":
    main()
