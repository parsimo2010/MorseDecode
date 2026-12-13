"""Seal the frozen corpus using checked compression receipts and table manifests."""

import argparse
import json
from pathlib import Path

from pack_windows import read, write
from verify import ensure, inventory, verify

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("cache", type=Path)
    args = p.parse_args()
    receipts = [read(f) for f in sorted((args.cache / "encoded").glob("*/*.json"))]
    ensure(sum(d["entries"] for d in receipts) == 1945756, "Missing compression receipts")
    info = args.out / "manifests"
    write(info / "window_audio.json", receipts)
    result = verify(args.out)
    ensure(
        result["status"]["verified"] == 224222 and sum(result["status"].values()) == 224513,
        "Wrong frozen catalogue",
    )
    write(info / "coverage.json", result)
    sums = inventory(args.out)
    expected = {r.split("  ", 1)[1] for r in sums.splitlines()}
    disk = {
        p.relative_to(args.out).as_posix()
        for p in args.out.rglob("*")
        if p.is_file() and p.name != "SHA256SUMS"
    }
    ensure(disk == expected, f"Unindexed files {sorted(disk ^ expected)[:10]}")
    (args.out / "SHA256SUMS").write_bytes(sums.encode())
    print(json.dumps(result, indent=2))
    print(len(disk), sum((args.out / f).stat().st_size for f in disk))
