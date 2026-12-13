"""Restore local originals or reproduce provider-hosted survey clips from checked inputs."""

import argparse
import hashlib
import io
import json
import math
import shutil
import struct
import subprocess
import tempfile
import wave
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from scipy import signal

RATE = 48000


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(path, expected):
    if sha(path) != expected:
        raise ValueError(f"SHA-256 mismatch in {path}")
    return path


def inside(folder, name):
    path = (folder / name).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError(f"Invalid relative path {name}")
    return path


def file_rows(root, table, filters=None, columns=None):
    for f in sorted((root / table).glob("*/*.parquet")):
        data = pq.read_table(f, filters=filters, columns=columns, use_threads=False)
        for batch in data.to_batches(max_chunksize=100):
            yield from batch.to_pylist()


def restore_local(root, row, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return check(target, row["sha256"])
    temp = target.with_suffix(target.suffix + ".tmp")
    with temp.open("wb") as out:
        for part in row["parts"]:
            path = inside(root, part["path"])
            if out.tell() != part["offset"] or path.stat().st_size != part["size"]:
                raise ValueError("Bad source part sequence")
            check(path, part["sha256"])
            with path.open("rb") as f:
                shutil.copyfileobj(f, out, 1 << 20)
    check(temp, row["sha256"]).replace(target)
    return target


def playback(row, path, scratch, sevenzip):
    up = row["upstream"]
    # Accept a whole CWformer checkout or a user-provided extracted member.
    if path.is_dir():
        expected = inside(path, row["original_path"])
        original = expected.with_suffix(".mp3") if up.get("decode") else expected
        path = original if original.exists() else inside(path, up.get("member") or original.name)
    if up.get("member") and sha(path) == up["archive_sha256"]:
        mp3 = scratch / "member.mp3"
        with mp3.open("wb") as f:
            subprocess.run(
                [sevenzip, "e", "-so", "-r", str(path.resolve()), up["member"]]
                if sevenzip
                else [
                    "node",
                    str(Path(__file__).with_name("rar.cjs")),
                    str(path.resolve()),
                    up["member"],
                ],
                stdout=f,
                check=True,
            )
        path = mp3
    check(path, up["sha256"])
    if up.get("decode"):
        import imageio_ffmpeg

        decoded = scratch / "native.wav"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-c:a",
                "pcm_f32le",
                str(decoded),
            ],
            check=True,
        )
        path = decoded
    return check(path, row["original_sha256"])


def survey_source(row, native, path):
    """Create a seek-independent, timestamp-free float WAV for a single recording."""
    if path.exists():
        return check(path, row["source_id"])
    if row["mode"] == "iq":
        check(native, row["source_id"])
        shutil.copyfile(native, path)
        return check(path, row["source_id"])
    temp = path.with_suffix(".partial")
    x, rate = sf.read(native, dtype="float32", always_2d=True)
    raw = x.astype("<f4", copy=False)
    if (
        raw.shape != (row["frames"], row["channels"])
        or rate != row["rate"]
        or hashlib.sha256(raw.tobytes()).hexdigest() != row["pcm_sha256"]
    ):
        raise ValueError("Decoded PCM differs. Check the pinned decoder and input container.")
    width = 4 * raw.shape[1]
    with temp.open("wb") as f:
        f.write(
            struct.pack(
                "<4sI4s4sIHHIIHH4sI",
                b"RIFF",
                raw.nbytes + 36,
                b"WAVE",
                b"fmt ",
                16,
                3,
                raw.shape[1],
                rate,
                width * rate,
                width,
                32,
                b"data",
                raw.nbytes,
            )
        )
        raw.tofile(f)
    check(temp, row["source_id"]).replace(path)
    return path


def survey(root, row, src, dest, windows=False, clips=False, wanted=None, verify_only=False):
    import find_cw

    code = row["source_id"]
    find_cw.check_registry(row)
    check(src, code)
    dest.mkdir(parents=True, exist_ok=True)
    find_cw.prepare(src, row, dest)
    intervals = defaultdict(dict)
    excerpts = defaultdict(list)
    expected = 0
    if clips:
        columns = [
            "window_id",
            "clip_id",
            "channel_json",
            "start_frame",
            "end_frame",
            "pcm_sha256",
        ]
        for c in file_rows(root, "clips", [("source_id", "=", code)], columns):
            if not c["window_id"] or (wanted and c["clip_id"] != wanted):
                continue
            ch = json.loads(c["channel_json"])
            k = ch["stream"], ch["slice_center_hz"], *ch["bounds_48k"]
            ident = c["window_id"]
            intervals[k][ident] = ch
            excerpts[k, ident].append(c)
            expected += 1
    if windows:
        cols = [
            "window_id",
            "stream",
            "slice_center_hz",
            "start_48k",
            "end_48k",
            "receiver_bin",
            "fft_seconds",
            "filter_hz",
        ]
        for r in file_rows(root, "windows", [("source_id", "=", code)], cols):
            if wanted and wanted != r["window_id"]:
                continue
            k = r["stream"], r["slice_center_hz"], r["start_48k"], r["end_48k"]
            intervals[k][r["window_id"]] = r
    if wanted and not intervals:
        raise ValueError("No eligible survey item for this source and ID")
    made = count = 0
    for k, channels in sorted(intervals.items()):
        x = find_cw.channelized(src, row, dest, *k)
        spectrum, n = find_cw.dsp.fft_block(x)
        for ident, ch in channels.items():
            if ch["fft_seconds"] != n:
                raise ValueError("Wrong time extent")
            pcm, _ = find_cw.dsp.render(
                spectrum, n, ch["receiver_bin"], len(x) // 6, ch["filter_hz"]
            )
            if hashlib.sha256(b"8000/2/" + pcm).hexdigest() != ident:
                raise ValueError(f"Window differs {ident}")
            count += 1
            if windows and not verify_only:
                find_cw.dsp.save_wave(inside(dest, ident + ".wav"), pcm)
            for c in excerpts[k, ident]:
                data = pcm[2 * c["start_frame"] : 2 * c["end_frame"]]
                if hashlib.sha256(data).hexdigest() != c["pcm_sha256"]:
                    raise ValueError(f"Incorrect clip {c['clip_id']}")
                if not verify_only:
                    find_cw.dsp.save_wave(inside(dest, c["clip_id"] + ".wav"), data)
                made += 1
    if made != expected:
        raise ValueError("Missing clip after reconstruction")
    return count, made


def wav_bytes(x, rate):
    b = io.BytesIO()
    sf.write(b, x, rate, format="WAV", subtype="PCM_16")
    return b.getvalue()


# This demodulation routine comes from CWformer (MIT). See CWformer-LICENSE.
def tune(iq, offset, width, guard):
    phase = np.arange(len(iq)) / RATE
    base = signal.sosfilt(
        signal.butter(4, width / 2, fs=RATE, output="sos"),
        iq * np.exp(-2j * np.pi * offset * phase),
    )
    level = 0.02
    gained = np.empty_like(base)
    for i in range(0, len(base), 480):
        section = base[i : i + 480]
        gained[i : i + 480] = section * min(128, 0.13 / max(0.00012, level))
        rms = np.sqrt(np.mean(abs(section) ** 2))
        level += (rms - level) * (
            1 - np.exp(-len(section) / (RATE * (0.04 if rms > level else 1.2)))
        )
    audio = (gained * np.exp(2j * np.pi * 700 * phase)).real[guard:]
    return np.clip(audio, -1, 1), int(np.count_nonzero(abs(audio) >= 1))


def replay_data(row, native, r, info, stream=None):
    """Replay the earlier CWformer receiver, preserving its original seeking rule."""
    rate = row["rate"]
    if row["family"] == "archive":
        check(native, r["sha256"])
        # The original archive audit also saved an 8 kHz review waveform.
        audio, _ = sf.read(native, always_2d=True, dtype="float64")
        d = math.gcd(rate, 8000)
        y = signal.resample_poly(audio[:, 0], 8000 // d, rate // d)
        raw = np.clip(np.rint(y * 32768), -32768, 32767).astype("<i2").tobytes()
        if hashlib.sha256(raw).hexdigest() != row["archive_pcm_sha256"]:
            raise ValueError("Archive review differs")
        out = io.BytesIO()
        with wave.open(out, "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            f.writeframes(raw)
        if hashlib.sha256(out.getvalue()).hexdigest() != row["archive_blind_sha256"]:
            raise ValueError("Archive WAVE header differs")
        return out.getvalue()
    # Original MP3 seeking depends on prior seeks, even for widely separated windows.
    with nullcontext(stream) if stream is not None else sf.SoundFile(native) as f:
        if row["family"] != "quadrature":
            a, b = round(info["start"] * rate), round(info["end"] * rate)
            f.seek(a)
            x = f.read(b - a, dtype="float32", always_2d=True)[:, info["channel"]]
            d = math.gcd(rate, 8000)
            y = signal.resample_poly(x, 8000 // d, rate // d)
            return wav_bytes(np.clip(y, -1, 1), 8000)
        shift = row["upstream"]["survey_shift_hz"]
        a, b = info["original_start_frame"], info["original_end_frame"]
        lead = min(a, rate)
        f.seek(a - lead)
        iq = f.read(b - a + lead, dtype="float32")
        z = iq[:, 0] + 1j * iq[:, 1]
        if shift:
            z = z * np.exp(-2j * np.pi * shift * np.arange(len(z)) / rate)
        if rate != RATE:
            z = signal.resample_poly(z, 1, rate // RATE)
        x, _ = tune(z, info["original_offset_hz"] - shift, 450, round(lead * RATE / rate))
        data = wav_bytes(x, RATE)
        if r["view"] == "audio":
            return data
        pcm, _ = sf.read(io.BytesIO(data), dtype="float32")
        return wav_bytes(signal.resample_poly(pcm, 1, 6), 8000)


def sessions(root, row, native, dest, verify_only=False):
    cols = ["window_id", "view", "sha256", "origin_json", "corpus"]
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    with sf.SoundFile(native) as stream:
        for r in file_rows(root, "receivers", [("source_id", "=", row["source_id"])], cols):
            data = replay_data(row, native, r, json.loads(r["origin_json"]), stream)
            if row["family"] != "archive" and hashlib.sha256(data).hexdigest() != r["sha256"]:
                raise ValueError(f"Historical review differs {r['corpus']} {r['window_id']}")
            n += 1
            if not verify_only:
                name = "blind" if r["view"] == "upstream" else r["view"]
                inside(dest, f"{r['window_id']}-{name}.wav").write_bytes(data)
    if not n:
        raise ValueError("No historical session views for this source")
    return n


def auxiliary(root, row, native, master, dest, verify_only=False, records=None):
    """Rebuild the two types of provider-hosted review excerpts and check both digests."""
    dest.mkdir(parents=True, exist_ok=True)
    edges = defaultdict(list)
    gaps = defaultdict(list)
    cols = ["item_id", "group", "origin_json", "frames", "pcm_sha256", "sha256"]
    if records is None:
        records = file_rows(root, "auxiliary", [("source_id", "=", row["source_id"])], cols)
    requested = set()
    for r in records:
        info = json.loads(r["origin_json"])
        if r["group"] == "edge-audit":
            key = info["corpus"], info["window"]
            edges[key].append((info["relative_start"], r))
        elif r["group"] == "boundary-audit":
            gaps[info["view"]].append((info, r))
        else:
            raise ValueError("Unrecognized provider audit")
        requested.add(r["item_id"])
    count = len(requested)

    def emit(pcm, first, record):
        samples = pcm[2 * first : 2 * (first + record["frames"])]
        if (
            len(samples) != 2 * record["frames"]
            or hashlib.sha256(samples).hexdigest() != record["pcm_sha256"]
        ):
            raise ValueError(f"Wrong review crop {record['item_id']}")
        out = io.BytesIO()
        with wave.open(out, "wb") as f:
            f.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            f.writeframes(samples)
        data = out.getvalue()
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("Wrong review WAV header")
        if not verify_only:
            inside(dest, record["item_id"] + ".wav").write_bytes(data)
        requested.remove(record["item_id"])

    if edges:
        with sf.SoundFile(native) as stream:
            fields = ["window_id", "view", "sha256", "origin_json", "corpus"]
            for r in file_rows(root, "receivers", [("source_id", "=", row["source_id"])], fields):
                data = replay_data(row, native, r, json.loads(r["origin_json"]), stream)
                if hashlib.sha256(data).hexdigest() != r["sha256"]:
                    raise ValueError(f"Receiver checksum failed {r['window_id']}")
                if r["view"] == "blind":
                    with wave.open(io.BytesIO(data)) as f:
                        if f.getframerate() != 8000:
                            raise ValueError("Unexpected rate")
                        pcm = f.readframes(f.getnframes())
                    for first, record in edges.pop((r["corpus"], r["window_id"]), ()):
                        emit(pcm, first, record)
    if gaps:
        import find_cw

        find_cw.check_registry(row)
        check(master, row["source_id"])
        find_cw.prepare(master, row, dest)
        for ident, excerpts in gaps.items():
            ch = excerpts[0][0]["channel"]
            x = find_cw.channelized(
                master, row, dest, ch["stream"], ch["slice_center_hz"], *ch["bounds_48k"]
            )
            spectrum, n = find_cw.dsp.fft_block(x)
            pcm, _ = find_cw.dsp.render(
                spectrum, n, ch["receiver_bin"], len(x) // 6, ch["filter_hz"]
            )
            if hashlib.sha256(b"8000/2/" + pcm).hexdigest() != ident:
                raise ValueError(f"Wrong blind window {ident}")
            for info, record in excerpts:
                emit(pcm, info["center"] - info["radius"], record)
    if requested:
        raise ValueError(f"Missing review crops {requested}")
    return count


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path, help="Dataset directory")
    p.add_argument("source", help="File name, event or source_id")
    p.add_argument("out", type=Path, help="Separate local directory to reconstruct into")
    p.add_argument(
        "--input", type=Path, help="Checked upstream download, extracted member or CWformer root"
    )
    p.add_argument(
        "--sevenzip", help="Use a 7-Zip executable instead of node-unrar-js for RAR files"
    )
    p.add_argument(
        "--auxiliary", action="store_true", help="Recover provider-hosted audit excerpts"
    )
    p.add_argument("--clips", action="store_true")
    p.add_argument("--windows", action="store_true")
    p.add_argument(
        "--sessions", action="store_true", help="Recover provider-hosted historical review views"
    )
    p.add_argument("--id", help="Limit --clips or --windows to a single item")
    p.add_argument("--verify-only", action="store_true", help="Do not write the derived WAV files")
    args = p.parse_args()
    data = json.loads((args.root / "manifests/recordings.json").read_bytes())
    candidates = [
        x for x in data["recordings"] if args.source in (x["file"], x["source_id"], x.get("event"))
    ]
    candidates += [x for x in data["derived"] if args.source in (x["file"], x["sha256"])]
    if len(candidates) != 1:
        p.error("Choose one exact source from manifests/recordings.json")
    row = candidates[0]
    if row.get("family") == "archive":
        audit = json.loads((args.root / "manifests/reconstruction.json").read_bytes())
        row.update({k: v for k, v in audit[row["event"]].items() if k.startswith("archive_")})
    if row.get("group") == "external" and not args.input:
        p.error("Acquire the permitted upstream file first at " + row["upstream"]["url"])
    if args.out.resolve().is_relative_to(args.root.resolve()):
        p.error("Use an output directory outside the dataset")
    if args.id and args.windows == args.clips:
        p.error("--id needs exactly one of --clips and --windows")
    if (args.auxiliary or args.sessions) and row.get("group") != "external":
        p.error("Local sessions and auxiliary examples are already stored as inline WAV")
    args.out.mkdir(parents=True, exist_ok=True)
    path = inside(args.out, row["file"])
    with tempfile.TemporaryDirectory(dir=args.out) as temp:
        if row.get("group") == "external":
            native = playback(row, args.input, Path(temp), args.sevenzip)
            survey_source(row, native, path)
            if args.auxiliary:
                n = auxiliary(
                    args.root, row, native, path, args.out / "auxiliary", args.verify_only
                )
                print("Audit excerpts", n)
            if args.sessions:
                print(
                    "Historical views",
                    sessions(args.root, row, native, args.out / "receivers", args.verify_only),
                )
        else:
            restore_local(args.root, row, path)
        print("Restored", path, row["sha256"])
        if args.windows or args.clips:
            if row.get("group") is None:
                p.error("A seeded noise derivative has no survey windows")
            n, c = survey(
                args.root,
                row,
                path,
                args.out / "survey",
                args.windows,
                args.clips,
                args.id,
                args.verify_only,
            )
            print("Survey windows", n, "extracts", c)


if __name__ == "__main__":
    main()
