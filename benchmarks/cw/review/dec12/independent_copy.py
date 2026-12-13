"""Run the frozen, independent offline readers in anonymous file order.

Each process imports just one reader from its own supplied source directory.
No ledger, answer key, catalog or decoder is given to that reader. Reproduce
the entire single-process control ledger byte for byte before using this on
recordings. Use Python 3.10 or later.
"""

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


def init(folder, side):
    global extract, reader
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[k] = "1"
    sys.path.insert(0, str(folder))
    import reader

    if Path(reader.__file__).resolve() != (folder / "reader.py").resolve():
        raise ValueError("Wrong reader import")
    if side == "g":
        model = reader.Reader()

        def extract(path):
            x = reader.samples(path)
            keys = model.read(x)
            row = dict(id=path.stem, text=reader.text_of(keys), chars=keys)
            reader.validate(row, path.stem, len(x))
            return row
    else:
        extract = reader.record


def process(paths):
    data = bytearray()
    for path in paths:
        row = extract(path)
        if row["id"] != path.stem:
            raise ValueError("Changed anonymous ID")
        data += (
            json.dumps(row, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n"
        ).encode("ascii")
    return data


def chunks(paths, size):
    for i in range(0, len(paths), size):
        yield paths[i : i + size]


def batch_jobs(pool, source, buffer):
    queue = deque()
    for group in source:
        queue.append((len(group), pool.submit(process, group)))
        if len(queue) == buffer:
            n, job = queue.popleft()
            yield n, job.result()
    while queue:
        n, job = queue.popleft()
        yield n, job.result()


def score(audio, out, method, side, workers, expected, match):
    paths = sorted(audio.glob("*.wav"), key=lambda p: p.stem)
    if len(paths) != expected or not paths or len({p.stem for p in paths}) != expected:
        raise ValueError("Incomplete anonymous folder")
    print(side, len(paths), "anonymous WAVs", workers, "workers", flush=True)
    tmp = out.with_suffix(".partial")
    if out.exists() or tmp.exists():
        raise ValueError("Use a new ledger path")
    t0 = time.perf_counter()
    total = 0
    with (
        ProcessPoolExecutor(workers, initializer=init, initargs=(method, side)) as workers_pool,
        tmp.open("xb") as f,
        gzip.GzipFile(
            filename="", fileobj=f, mode="wb", mtime=0, compresslevel=5 if side in ("o", "z") else 6
        ) as z,
    ):
        for n, buf in batch_jobs(workers_pool, chunks(paths, 32), 3 * workers):
            if n != buf.count(b"\n"):
                raise ValueError("Missing records")
            # Preserve the original writer's compression block boundaries.
            for line in buf.splitlines(keepends=True):
                z.write(line)
            total += n
            if total % 1024 == 0 or total == len(paths):
                print(
                    total,
                    len(paths),
                    round(total / (time.perf_counter() - t0), 2),
                    "per second",
                    flush=True,
                )
    if total != expected:
        raise ValueError("Record count mismatch")
    h = hashlib.sha256()
    with tmp.open("rb") as f:
        for part in iter(lambda: f.read(1048576), b""):
            h.update(part)
    if match and h.hexdigest() != match:
        raise ValueError("Ledger did not reproduce the reference reader")
    with gzip.open(tmp, "rb") as f:
        for path, row in zip(paths, f, strict=True):
            if json.loads(row)["id"] != path.stem:
                raise ValueError("ID mismatch")
    tmp.replace(out)
    print(total, h.hexdigest(), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("side", choices=("g", "h", "j", "k", "o", "p", "y", "z"))
    p.add_argument("method", type=Path)
    p.add_argument("audio", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--expect", type=int, required=True)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--match", help="SHA256 for byte-identical challenge verification")
    a = p.parse_args()
    score(a.audio, a.output, a.method, a.side, a.workers, a.expect, a.match)
