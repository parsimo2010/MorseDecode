"""Inventory and survey receiver audio or complex I/Q before a blind CW review."""

import argparse
import gzip
import hashlib
import json
import os
import re
import time
import wave
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

import cw_search as dsp
import numpy as np
import soundfile as sf
from scipy import fft

RATE = dsp.RATE
AUDIO = dsp.AUDIO
TILE = dsp.TILE
EXTENSIONS = {
    ".wav",
    ".flac",
    ".mp3",
    ".ogg",
    ".raw",
    ".iq",
    ".cf32",
    ".cs16",
    ".sigmf-data",
}


def json_bytes(row):
    return (json.dumps(row, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def store_json(path, row):
    tmp = path.with_suffix(".partial")
    tmp.write_bytes((json.dumps(row, indent=2, allow_nan=False) + "\n").encode())
    tmp.replace(path)


def timestamp(value, format):
    return datetime.strptime(value, format).replace(tzinfo=timezone.utc).isoformat()


def identify(path, mode="auto", rate=None, center=None):
    """Recognize supported formats. Never treat arbitrary stereo audio as I/Q."""
    suffix = path.suffix.lower()
    name = path.name
    fields = {}
    by_name = re.fullmatch(r"gqrx_(\d{8}_\d{6})_(\d+)(.*)", path.stem, re.I)
    if by_name:
        fields["start_utc"] = timestamp(by_name[1], "%Y%m%d_%H%M%S")
        fields["center_hz"] = int(by_name[2])
    web = re.fullmatch(
        r"websdr_recording_(\d{4}-\d\d-\d\dT\d\d_\d\d_\d\dZ)_([0-9.]+)kHz",
        path.stem,
        re.I,
    )
    if web:
        fields.update(
            start_utc=timestamp(web[1], "%Y-%m-%dT%H_%M_%SZ"),
            center_hz=round(float(web[2]) * 1000),
        )
    if mode == "auto" and name.startswith("HDSDR_") and suffix in (".raw", ".wav") and ("_RF" in name):
        if suffix == ".raw" and ("_pcm16_" not in name or rate not in (None, RATE)):
            raise ValueError(f"Confirm --mode and --rate for {name}")
        try:
            item = dsp.inspect(path)
        except (ValueError, IndexError, OverflowError):
            if suffix == ".raw":
                raise ValueError(f"Confirm the raw format and sample rate for {name}")
        else:
            if center is not None:
                item["center_hz"] = center
            return dict(item, mode="cs16", channels=2)
    if suffix == ".sigmf-data" and mode == "auto":
        meta = json.loads(path.with_suffix(".sigmf-meta").read_bytes())
        rate = meta["global"]["core:sample_rate"]
        kind = meta["global"]["core:datatype"]
        mode = {"ci16_le": "cs16", "cf32_le": "cf32"}[kind]
        captures = meta.get("captures", [])
        if len(captures) > 1 or (captures and captures[0].get("core:sample_start", 0) != 0):
            raise ValueError(f"Split multi-tune SigMF at the listed capture boundaries for {name}")
        if captures:
            fields.update(
                center_hz=captures[0].get("core:frequency"),
                start_utc=captures[0].get("core:datetime"),
            )
    if mode == "auto" and suffix in (".raw", ".cf32", ".cs16", ".iq"):
        gq = re.fullmatch(r"_(\d+)_fc", by_name[3]) if by_name else None
        if gq:
            mode = "cf32"
            rate = rate or int(gq[1])
        elif suffix in (".cf32", ".cs16"):
            mode = suffix[1:]
        else:
            raise ValueError(f"Pass --mode cs16 or cf32 and --rate for {name}")
    if mode in ("cf32", "cs16"):
        if not rate or int(rate) != rate or rate < 1000:
            raise ValueError(f"Pass the integer native sample rate for {name}")
        frames, lost = divmod(path.stat().st_size, 8 if mode == "cf32" else 4)
        if lost:
            raise ValueError("Incomplete raw I/Q frame in " + name)
        fields.update(payload_byte=0, channels=2)
    else:
        inf = sf.info(path)
        rate = inf.samplerate
        frames = inf.frames
        fields["channels"] = inf.channels
        if mode == "auto":
            mode = (
                "iq"
                if (by_name and "-IQ-" in name.upper())
                or name.startswith(("HDSDR_", "Winrad_", "IQ-"))
                and inf.channels == 2
                else "audio"
            )
        if mode == "iq" and inf.channels != 2:
            raise ValueError("I/Q requires a stereo source")
    if center is not None:
        fields["center_hz"] = center
    if frames <= 0:
        raise ValueError("Empty recording " + name)
    return dict(
        file=name,
        sha256=dsp.digest(path),
        frames=frames,
        rate=int(rate),
        mode=mode,
        **fields,
    )


def raw_samples(path, src, a, b, channel=0):
    if not (0 <= a < b <= src["frames"]):
        raise ValueError((a, b, src["frames"]))
    size = b - a
    mode = src["mode"]
    if mode in ("cf32", "cs16"):
        dt = "<i2" if mode == "cs16" else "<f4"
        x = np.memmap(
            path,
            mode="r",
            dtype=dt,
            offset=src.get("payload_byte", 0) + a * np.dtype(dt).itemsize * 2,
            shape=(size, 2),
        )
        result = np.array(x, copy=True, dtype="f").view("F").reshape(-1)
        if mode == "cs16":
            result /= 32768
    else:
        values, sr = sf.read(path, start=a, frames=size, always_2d=True, dtype="float32")
        if sr != src["rate"] or len(values) != size:
            raise ValueError(
                f"Input clock changed, or compressed source requires a PCM conversion {path.name}"
            )
        if mode == "iq":
            result = np.ascontiguousarray(values).view("F").reshape(-1)
        else:
            result = values[:, channel].astype("F")
    if not np.isfinite(result).all():
        raise ValueError("Nonfinite input in " + path.name)
    return result


def slices(src):
    """Disjoint usable bands. Each 48 kHz output has skirts to support boundary carriers."""
    rate = src["rate"]
    lo = 0 if src["mode"] == "audio" else -(rate // 2)
    hi = rate - rate // 2
    if rate <= RATE:
        return [(0, lo, hi)]
    groups = (hi - lo + 43999) // 44000
    edges = np.rint(np.linspace(lo, hi, groups + 1)).astype("i").tolist()
    return [((a + b) // 2, a, b) for a, b in zip(edges, edges[1:])]


def convert_chunk(x, rate, centers):
    # One second, integer-Hz grid. Slice offsets map back to the original frequency exactly.
    spectrum = fft.fft(x)
    if len(x) != rate:
        raise ValueError("Need exactly one second")
    bins = dsp.bins(1, RATE)
    block = centers[:, None] + bins[None, :]
    good = (block >= -(rate // 2)) & (block < rate - rate // 2)
    block %= rate
    base = spectrum[block]
    base[~good] = 0
    if rate > RATE:
        # Suppress wraparound and keep the central +/-22 kHz unchanged.
        taper = np.clip((24000 - abs(bins)) / 2000.0, 0, 1)
        base *= np.sin(0.5 * np.pi * taper).astype("f") ** 2
    return fft.ifft(base, axis=1) * (RATE / rate)


def prepare(path, src, root):
    """Keep a local channelizer cache only when multiple frequency slices are needed."""
    rate = src["rate"]
    if rate <= RATE:
        return
    if rate % 10:
        raise ValueError("For wideband input choose a rate divisible by ten")
    for ch in src["streams"]:
        base = root / "base" / f"{src['sha256']}-{ch}"
        base.mkdir(parents=True, exist_ok=True)
        centers = np.array([t[0] for t in slices(src)], dtype="i")
        count = (src["frames"] * RATE + rate - 1) // rate
        targets = [base / f"{hz}.cf32" for hz in centers]
        stamp = base / "ready.json"
        if stamp.exists():
            if json.loads(stamp.read_bytes()) != src or any(
                p.stat().st_size != 8 * count for p in targets
            ):
                raise ValueError("Resumed channelizer inputs differ")
            continue
        outputs = [np.memmap(p, dtype="<c8", mode="w+", shape=(count,)) for p in targets]
        overlap = rate // 10
        step = rate - 2 * overlap
        for j in range(0, src["frames"], step):
            a, b = max(0, j - overlap), min(src["frames"], j + step + overlap)
            x = raw_samples(path, src, a, b, ch)
            input_data = np.zeros(rate, dtype="F")
            i = a - j + overlap
            input_data[i : i + len(x)] = x
            block = convert_chunk(input_data, rate, centers)
            # Every one-second FFT starts a fresh local oscillator. Rotate the
            # output to the absolute sample clock before joining retained samples.
            cycles = (centers.astype("i8") * ((j - overlap) % rate)) % rate
            block *= np.exp(-2j * np.pi * cycles / rate).astype("F")[:, None]
            left = j * RATE // rate
            width = min(count - left, 4 * RATE // 5)
            for k, target in enumerate(outputs):
                target[left : left + width] = block[k, RATE // 10 : RATE // 10 + width]
        for target in outputs:
            target.flush()
        store_json(stamp, src)


def channelized(path, src, folder, ch, center, begin, end):
    rate = src["rate"]
    if rate > RATE:
        x = np.memmap(
            folder / "base" / f"{src['sha256']}-{ch}" / f"{center}.cf32",
            dtype="<c8",
            mode="r",
        )
        return np.array(x[begin:end], copy=True)
    if rate == RATE:
        return raw_samples(path, src, begin, end, ch)
    # Use Fourier resampling per second with overlap, covering only the original bandwidth.
    # This avoids interpolation mirror peaks from a lower-rate audio file.
    # 11025 Hz has an integer number of samples per 200 ms but not per 100 ms.
    width = RATE * 4 // 5 if rate % 10 == 0 else RATE * 3 // 5 if rate % 5 == 0 else RATE
    margin = (RATE - width) // 2
    output = np.zeros(end - begin, dtype="F")
    for pos in range(begin // width * width, end, width):
        anchor = (pos - margin) * rate // RATE
        a, b = max(anchor, 0), min(src["frames"], anchor + rate)
        block = np.zeros(rate, dtype="F")
        if a < b:
            block[a - anchor : b - anchor] = raw_samples(path, src, a, b, ch)
        temp = convert_chunk(block, rate, np.array([0], dtype="i"))[0]
        i = max(begin, pos)
        stop = min(end, pos + width)
        output[i - begin : stop - begin] = temp[margin + i - pos : margin + stop - pos]
    return output


def detect(x, threshold=0.95, *, drift_pass=False):
    """Run the four searches and optional coherent slope bank. Keep every earlier center."""
    spectrum, n = dsp.fft_block(x)
    tracks = []
    seen = []
    primary = []
    for pos, score, peak in dsp.peaks(x):
        k = dsp.locate(spectrum, n, pos)
        if any(abs(k - p) < 10 * n for p in seen):
            tracks.append([pos, score, peak, k, "duplicate"])
            continue
        seen.append(k)
        tests = dsp.morphology(dsp.baseband(spectrum, n, k, dsp.GRID)[: len(x) * dsp.GRID // RATE])
        tracks.append([pos, score, peak, k, tests])
        if dsp.plausible(tests):
            primary.append([k, score, 450, "primary"])
    faint = dsp.weak_peaks(x, spectrum, n)
    deep = [
        [k, score, 240, "deep"] for k, score, _ in faint if all(abs(k - v[0]) > 9 * n for v in primary)
    ]

    def pack(rows):
        return dict(channels=[dict(k=k) for k, *_ in rows], peaks=tracks)

    events, placed = dsp.proposals(x, n, pack(primary), pack(deep))
    transient = [[k, score, 184, "transient"] for k, score, _ in placed]
    earlier = primary + deep + transient
    short = dsp.bursts(x, threshold)
    burst = [
        [k, score, 168, "burst"]
        for k, score in dsp.incremental(short, [r[0] for r in earlier], n, threshold)
    ]
    chosen = earlier + burst
    peaks = dict(primary=tracks, deep=faint, transient=events, burst=short)
    if drift_pass:
        peaks["drift"] = dsp.new_sweeps(dsp.slope_spectrum(x), 16, [r[0] for r in chosen], n)
        chosen.extend([k, score, 184, "drift"] for k, score in peaks["drift"])
    return spectrum, n, chosen, peaks


def survey(job):
    (
        root,
        path,
        src,
        ch,
        center,
        lo,
        hi,
        left,
        right,
        begin,
        end,
        split,
        threshold,
        output,
        *options,
    ) = job
    drift_pass = bool(options and options[0])
    key = f"{src['sha256'][:20]}_{ch}_{center:+010}_{left:013}"
    ledger = root / "tiles" / (key + ".json.gz")
    if ledger.exists():
        with gzip.open(ledger, "rb") as file:
            row = json.load(file)
        if (
            row["sha256"],
            row["threshold"],
            row["bounds"],
            row["tile"],
            row["split"],
        ) != (
            src["sha256"],
            threshold,
            [begin, end],
            [left, right],
            split,
        ):
            raise ValueError("Stale survey " + key)
        if drift_pass != ("drift" in row["peaks"]):
            raise ValueError("Changed drift setting " + key)
        return key, len(row["channels"])
    x = channelized(path, src, root, ch, center, begin, end)
    spectrum, n, chosen, peaks = detect(x, threshold, drift_pass=drift_pass)
    channels = []
    for k, score, width, method in chosen:
        nominal = center + k / n
        if not lo <= nominal < hi:
            continue
        if len(x) < 6:
            continue
        pcm, gain = dsp.render(spectrum, n, k, len(x) // 6, width)
        ident = hashlib.sha256(b"8000/2/" + pcm).hexdigest()
        if output:
            target = root / "blind/audio" / (ident + ".wav")
            tmp = target.with_suffix(f".{os.getpid()}.partial")
            dsp.save_wave(tmp, pcm)
            tmp.replace(target)
        channels.append(
            dict(
                id=ident,
                k=k,
                gain=gain,
                width=width,
                pitch=700,
                peak=score,
                search=method,
            )
        )
    row = dict(
        sha256=src["sha256"],
        file=src["file"],
        n=n,
        split=split,
        stream=ch,
        center=center,
        band=[lo, hi],
        bounds=[begin, end],
        tile=[left, right],
        threshold=threshold,
        peaks=peaks,
        channels=channels,
    )
    tmp = ledger.with_suffix(".partial")
    tmp.write_bytes(gzip.compress(json_bytes(row), compresslevel=3, mtime=0))
    tmp.replace(ledger)
    return key, len(channels)


def jobs(folder, root, src, threshold, output=True):
    for lower, upper, split in src["partition"]:
        # Preserve native source partitions. Window timestamps use the common 48 kHz grid.
        a = (lower * RATE + src["rate"] - 1) // src["rate"]
        b = (upper * RATE + src["rate"] - 1) // src["rate"]
        for ch in src["streams"]:
            for center, lo, hi in slices(src):
                for left in range(a, b, TILE * RATE):
                    right = min(b, left + TILE * RATE)
                    begin = max(a, left - 4 * RATE)
                    end = min(b, right + 4 * RATE)
                    yield (
                        root,
                        folder / src["file"],
                        src,
                        ch,
                        center,
                        lo,
                        hi,
                        left,
                        right,
                        begin,
                        end,
                        split,
                        threshold,
                        output,
                    )


def check_registry(src):
    cursor = 0
    if Path(src["file"]).name != src["file"] or not src["streams"]:
        raise ValueError("Invalid source")
    if src["mode"] not in ("audio", "iq", "cf32", "cs16") or not re.fullmatch(
        "[0-9a-f]{64}", src["sha256"]
    ):
        raise ValueError("Unknown encoding or invalid source digest")
    if src["rate"] != RATE and len(src["partition"]) > 1:
        raise ValueError(
            "Split this recording at native sample boundaries before resampling across partitions"
        )
    if len(set(src["streams"])) != len(src["streams"]) or (
        src["mode"] != "audio" and src["streams"] != [0]
    ):
        raise ValueError("I/Q needs one complex stream and audio needs distinct channel indices")
    if any(not 0 <= ch < src["channels"] for ch in src["streams"]):
        raise ValueError("Invalid source channel")
    for a, b, split in src["partition"]:
        if not (a == cursor and a < b <= src["frames"] and split):
            raise ValueError("Invalid split")
        cursor = b
    if cursor != src["frames"]:
        raise ValueError("Incomplete split")


def inventory(args):
    if args.manifest:
        rows = json.loads(args.manifest.read_bytes())
        for row in rows:
            check_registry(row)
        return rows
    files = (
        [args.source]
        if args.source.is_file()
        else sorted(f for f in args.source.iterdir() if f.is_file() and f.suffix.lower() in EXTENSIONS)
    )
    rows = []
    for path in files:
        item = identify(path, args.mode, args.rate, args.center)
        item["partition"] = [[0, item["frames"], "unassigned"]]
        item["streams"] = list(range(item["channels"])) if item["mode"] == "audio" else [0]
        rows.append(item)
    if not rows:
        raise ValueError("No suitable source files")
    return rows


def seal(root, registry, threshold, verify):
    expected = set()
    count = Counter()
    totals = {}
    tmp = root / "survey.partial"
    with (
        tmp.open("wb") as f,
        gzip.GzipFile("", mode="wb", fileobj=f, mtime=0, compresslevel=5) as archive,
    ):
        for row in registry:
            sizes = Counter()
            for job in jobs(root, root, row, threshold):
                _, _, src, ch, center, lo, hi, left, right, begin, end, split, _, _ = job
                key = f"{src['sha256'][:20]}_{ch}_{center:+010}_{left:013}"
                with gzip.open(root / "tiles" / (key + ".json.gz"), "rb") as file:
                    data = json.load(file)
                if (
                    data["sha256"],
                    data["bounds"],
                    data["split"],
                    data["tile"],
                    data["band"],
                    data["threshold"],
                ) != (
                    src["sha256"],
                    [begin, end],
                    split,
                    [left, right],
                    [lo, hi],
                    threshold,
                ):
                    raise ValueError("Inconsistent map " + key)
                archive.write(json_bytes(data))
                sizes["tiles"] += 1
                sizes["time_frequency_cells"] += (right - left) * (hi - lo)
                for obs in data["channels"]:
                    ident = obs["id"]
                    if verify:
                        file = root / "blind/audio" / (ident + ".wav")
                        with wave.open(str(file), "rb") as wav:
                            if (
                                wav.getnchannels(),
                                wav.getframerate(),
                                wav.getsampwidth(),
                                wav.getnframes(),
                            ) != (1, AUDIO, 2, (end - begin) // 6):
                                raise ValueError("Wrong playback clock")
                            if (
                                hashlib.sha256(b"8000/2/" + wav.readframes(wav.getnframes())).hexdigest()
                                != ident
                            ):
                                raise ValueError("Changed review audio")
                    expected.add(ident)
                    sizes[obs["search"]] += 1
                    sizes["channels"] += 1
            width = src["rate"] if src["mode"] != "audio" else src["rate"] - src["rate"] // 2
            if sizes["time_frequency_cells"] != (
                (src["frames"] * RATE + src["rate"] - 1) // src["rate"]
            ) * width * len(src["streams"]):
                raise ValueError("Source coverage incomplete")
            totals[row["file"]] = dict(sizes)
            count.update(sizes)
    tmp.replace(root / "survey.jsonl.gz")
    if expected != {p.stem for p in (root / "blind/audio").glob("*.wav")}:
        raise ValueError("Blind folder differs from source map")
    summary = dict(
        total=dict(count),
        files=totals,
        unique_wavs=len(expected),
        verified_pcm=verify,
        survey_sha256=dsp.digest(root / "survey.jsonl.gz"),
        source_lock=dsp.digest(root / "captures.json"),
        sorted_ids_sha256=hashlib.sha256("".join(sorted(expected)).encode()).hexdigest(),
    )
    store_json(root / "coverage.json", summary)
    (root / "blind/ready").write_bytes(b"complete\n")
    print("Verified coverage", dict(count), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--manifest",
        type=Path,
        help="Source descriptors and split boundaries from inventory",
    )
    parser.add_argument("--mode", choices=["auto", "audio", "iq", "cs16", "cf32"], default="auto")
    parser.add_argument("--rate", type=int)
    parser.add_argument("--center", type=int)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=0.95)
    parser.add_argument("--drift-pass", action="store_true", help="Include coherent drift trials")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--verify-pcm", action="store_true")
    args = parser.parse_args()
    root = args.out.resolve()
    if not args.source.exists():
        parser.error("No such recording or input folder")
    if args.threshold <= 0 or args.workers < 1:
        parser.error("Use a positive burst threshold and worker count")
    data = inventory(args)
    if not data:
        parser.error("Empty recording manifest")
    if args.inventory_only:
        if root.exists():
            raise FileExistsError(root)
        store_json(root, data)
        return
    folder = args.source.parent if args.source.is_file() else args.source
    for sub in ("tiles", "blind/audio"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    manifest = root / "captures.json"
    if manifest.exists() and data != json.loads(manifest.read_bytes()):
        raise ValueError("Use separate directories for distinct packs")
    parameters = dict(threshold=args.threshold, grid=RATE, pitch=700, version=1)
    if args.drift_pass:
        parameters.update(drift=True, version=2)
    parameter_file = root / "settings.json"
    if parameter_file.exists() and json.loads(parameter_file.read_bytes()) != parameters:
        raise ValueError("Use a fresh output directory for changed settings")
    store_json(parameter_file, parameters)
    store_json(manifest, data)
    if len(set(r["sha256"] for r in data)) != len(data):
        raise ValueError("Separate or deduplicate identical sources before processing")
    n = total = 0
    start = time.perf_counter()
    with ProcessPoolExecutor(args.workers) if args.workers > 1 else nullcontext() as workers:
        for row in data:
            check_registry(row)
            path = folder / row["file"]
            if args.manifest and dsp.digest(path) != row["sha256"]:
                raise ValueError("Changed source " + row["file"])
            tasks = list(jobs(folder, root, row, args.threshold))
            if args.drift_pass:
                tasks = [job + (True,) for job in tasks]
            print(row["file"], len(tasks), "tiles", flush=True)
            prepare(path, row, root)
            rows = workers.map(survey, tasks) if workers is not None else map(survey, tasks)
            for i, (key, channels) in enumerate(rows):
                total += channels
                n += 1
                if i % 10 == 0 or i + 1 == len(tasks):
                    print(
                        n,
                        i + 1,
                        len(tasks),
                        key,
                        channels,
                        total,
                        round(time.perf_counter() - start, 1),
                        flush=True,
                    )
    seal(root, data, args.threshold, args.verify_pcm)


if __name__ == "__main__":
    main()
