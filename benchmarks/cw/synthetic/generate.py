"""Rebuild the paired, receiver-matched stress suite from the checked-in field WAVs.

From the checkout: python -m benchmarks.cw.synthetic.generate --output NEW_DIRECTORY
Use --select to form a new deterministic cohort instead of replaying parents.tsv.
"""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import wave

import numpy as np
from scipy import signal
from scipy.ndimage import gaussian_filter1d

from benchmarks.cw import benchmark, measure

HERE = Path(__file__).resolve().parent
RATE = 8000
VARIANTS = ("noise-4db", "noise-0db", "noise-m2db", "qrm-m6db", "qrm-0db", "qrm-p6db", "qrm-weak",
            "slow", "fast", "irregular", "irregular-noise", "slow-irregular-noise")
MESSAGES = ("CQ TEST DE W7NX", "TU 5NN 08", "DE G4KW K", "QRL? CQ DX", "R UR 579 CO",
            "CQ POTA DE N2FC", "BK RIG HR", "AGN NR? K")


class Rejected(ValueError):
    """A candidate failed audio quality checks before decoder scoring."""


def seed_for(identity):
    return int.from_bytes(sha256(identity.encode()).digest()[:8], "little")


def require(ok, message):
    if not ok:
        raise Rejected(message)


def tone(x, hint):
    f, p = signal.welch(x, RATE, nperseg=min(2048, len(x)), nfft=8192)
    bins = np.flatnonzero(abs(f - hint) <= 20)
    return f[bins[np.argmax(p[bins])]]


def observed_marks(x, pitch, codes, prior=None):
    """Measure every transition afresh. Reject missing pulses and ambiguous mark lengths."""
    t = np.arange(len(x)) / RATE
    base = signal.resample_poly(x * np.exp(-2j * np.pi * pitch * t), 1, 8)
    env = abs(gaussian_filter1d(base, 2.5))
    lo, hi = np.percentile(env, [12, 89])
    dits = np.array(list("".join(codes))) == "."
    for frac in (0.48, 0.42, 0.54, 0.36, 0.60, 0.3):
        runs = measure.pulses(env, lo + frac * (hi - lo))
        if len(runs) != len(dits):
            continue
        durations = np.diff(runs).ravel()
        # Verify that hard classification of the measured pulses yields every inherited element.
        unit = np.median(durations / np.where(dits, 1, 3))
        if not np.array_equal(durations < 1.85 * unit, dits):
            continue
        if prior is not None and np.max(abs(runs - prior)) > max(7, 0.24 * unit):
            continue
        return runs
    raise Rejected("complete unambiguous keying unavailable")


def edge_guide(runs, codes, pitch):
    groups = np.split(runs, np.cumsum([len(s) for s in codes])[:-1])
    return dict(pitch=pitch, edges=[[(a / 1000, b / 1000, mark) for (a, b), mark in zip(group, code)]
                                    for group, code in zip(groups, codes)])


def check_boundaries(runs, codes, word_starts):
    # A mark-preserving warp could still turn a short word space into a letter space.
    # Keep only complete excerpts where all three gap populations remain ordered.
    gaps = np.diff(runs.ravel())[1::2]
    classes = np.zeros(len(gaps), dtype=int)
    ends = np.cumsum([len(s) for s in codes])[:-1]
    for i, last in enumerate(ends, 1):
        classes[last - 1] = 2 if i in word_starts else 1
    populations = [gaps[classes == k] for k in range(3) if np.any(classes == k)]
    require(all(np.min(b) > 1.12 * np.max(a) for a, b in zip(populations, populations[1:])),
            "letter or word boundary lost")


def rounded_pcm(samples):
    gain = min(1.0, 30000 / np.max(abs(samples)))
    return np.rint(samples * gain).astype("<i2"), gain


class Receiver:
    """The positive-frequency response of the render that supplied the field audio."""

    def __init__(self, channel):
        self.center = channel.get("filter_center_audio_hz", channel["tone_hz"])
        self.width = channel["filter_hz"]
        self.order = channel.get("butterworth_order")
        self.taps = None
        if self.order is None:
            self.taps = signal.firwin(channel.get("taps", channel.get("filter_taps", 401)),
                                      self.width / 2, fs=RATE,
                                      window=channel.get("window", channel.get("filter_window", "hamming")))
        self.low = max(400, self.center - self.width / 2)
        self.high = min(1000, self.center + self.width / 2)

    def filter(self, samples):
        """Use the original zero-phase RF channel response at its actual audio offset."""
        if self.taps is not None:
            k = np.arange(len(self.taps)) - len(self.taps) // 2
            impulse = 2 * self.taps * np.cos(2 * np.pi * self.center * k / RATE)
            return signal.fftconvolve(samples, impulse, mode="same")
        padded = np.pad(samples, RATE // 2)
        f = np.fft.rfftfreq(len(padded), 1 / RATE)
        response = (1 + (abs(f - self.center) / (self.width / 2)) ** (2 * self.order)) ** -0.5
        return np.fft.irfft(np.fft.rfft(padded) * response, n=len(padded))[RATE//2:-RATE//2]


def power_stats(x, pitch, runs):
    # Use the same physical key-down and key-up interiors for both stations' levels.
    t = np.arange(len(x)) / RATE
    base = signal.resample_poly(x * np.exp(-2j * np.pi * pitch * t), 1, 8)
    padded = np.pad(base, 256)
    spec = np.fft.fft(padded)
    spec[abs(np.fft.fftfreq(len(padded), 0.001)) > 125] = 0
    power = abs(np.fft.ifft(spec)[256:-256]) ** 2
    def inside(intervals):
        out = []
        for a, b in intervals:
            inset = max(5, (b - a) // 4)
            if b - a - 2 * inset >= 6:
                out.append(np.mean(power[a + inset:b - inset]))
        return np.median(out) if out else np.nan
    on = inside(runs)
    off = inside(zip(runs[:-1, 1], runs[1:, 0]))
    return on - off, off


def add_noise(x, receiver, guide, text, target_db, rng):
    # Fit the finite sample actually saved, using the original key boundaries. Very short
    # noise realizations can have dissimilar on/off power even without the intended signal.
    runs = np.array([(round(a * 1000), round(b * 1000)) for group in guide["edges"] for a, b, _ in group])
    target_power, native_floor = power_stats(x, guide["pitch"], runs)
    for attempt in range(4):
        noise = receiver.filter(rng.standard_normal(len(x) + 2 * RATE))[RATE:-RATE]
        def snr(gain):
            pcm, _ = rounded_pcm(x + noise * gain)
            m = measure.measure(pcm, RATE, text, guide)
            return m.get("snr_250hz_db", -100)
        left, right = 0, np.std(x) / np.std(noise)
        for _ in range(6):
            if snr(right) <= target_db:
                break
            right *= 2
        else:
            continue
        for _ in range(15):
            gain = (left + right) / 2
            value = snr(gain)
            if abs(value - target_db) <= 0.12:
                mixed = x + gain * noise
                pcm, scale = rounded_pcm(mixed)
                residual = pcm.astype(float) / scale - x
                _, added_floor = power_stats(residual, guide["pitch"], runs)
                component_snr = 10 * np.log10(target_power / (native_floor + added_floor))
                f, p = signal.welch(residual, RATE, nperseg=min(2048, len(x)))
                in_filter = abs(f - receiver.center) <= receiver.width / 2
                fraction = np.sum(p[in_filter]) / np.sum(p)
                if abs(component_snr - target_db) > 2.5 or fraction < 0.8:
                    break
                params = dict(requested_snr_250hz_db=target_db, noise_draw=attempt + 1)
                qa = dict(component_snr_250hz_db=round(float(component_snr), 2),
                          added_noise_in_receiver_width_pct=round(float(fraction) * 100, 2))
                return mixed, params, qa
            if value > target_db:
                left = gain
            else:
                right = gain
    raise Rejected("noise realization could not meet measured SNR")


def competitor(x, mix_base, pitch, runs, receiver, relative_db, rng):
    # Choose inside the actual off-center parent passband AND the normal decoder band.
    sign = rng.choice([-1, 1])
    offsets = rng.permutation([65, 78, 96, 117, 143, 167])
    choices = [pitch + s * delta for delta in offsets for s in (sign, -sign)
               if receiver.low + 32 <= pitch + s * delta <= receiver.high - 32]
    require(choices, "no second carrier fits filter with keying sidebands")
    frequency = choices[0]
    wpm = int(rng.integers(19, 36))
    message = str(rng.choice(MESSAGES))
    words = []
    for word in message.split():
        groups = ["0".join("1" * (1 if k == "." else 3) for k in measure.CODES[c]) for c in word]
        words.append("000".join(groups))
    cycle = np.frombuffer(("0000000".join(words) + "0000000").encode(), "u1") - ord("0")
    t = np.arange(len(x)) / RATE
    # Let the reviewed target establish its identity before a second transmission enters.
    start = runs[min(2, len(runs)-1), 1] / 1000 + rng.uniform(0.04, 0.12)
    ticks = np.floor(np.maximum(t - start, 0) * wpm / 1.2).astype(int)
    keyed = (t >= start) * cycle[ticks % len(cycle)]
    intervals = measure.pulses(keyed[::8], 0.5)
    require(len(intervals) >= 5, "too little overlapping keying")
    win = np.hanning(round(0.008 * RATE))
    envelope = signal.convolve(keyed, win / win.sum(), mode="same")
    amplitude = 1 + 0.10 * np.sin(2 * np.pi * rng.uniform(0.19, 0.8) * t)
    waveform = receiver.filter(envelope * amplitude * np.sin(2 * np.pi * frequency * t + rng.uniform(0, 6.28)))
    target_power, _ = power_stats(x, pitch, runs)
    comp_power, _ = power_stats(waveform, frequency, intervals)
    require(min(target_power, comp_power) > 0, "unresolved station levels")
    added = waveform * np.sqrt(target_power / comp_power * 10 ** (relative_db / 10))
    pcm, gain = rounded_pcm(mix_base + added)
    # Inspect the post-quantization difference from the scaled parent, including the receiver filter.
    residual = pcm.astype(float) / gain - mix_base
    f, p = signal.welch(residual, RATE, nperseg=min(2048, len(x)), nfft=8192)
    peak = f[np.argmax(p)]
    retained = np.sum(p[(f >= receiver.low) & (f <= receiver.high)]) / np.sum(p)
    _, background = signal.welch(x, RATE, nperseg=min(2048, len(x)), nfft=8192)
    bins = abs(f - frequency) <= 12
    margin = 10 * np.log10(np.sum(p[bins]) / np.sum(background[bins]))
    realized, _ = power_stats(residual, peak, intervals)
    level = 10 * np.log10(realized / target_power)
    active = np.zeros(len(keyed), dtype=bool)
    for a, b in runs:
        active[8*a:8*b] = True
    overlap = np.mean(keyed[active])
    require(abs(peak - frequency) < 2 and retained >= 0.99 and margin >= 6 and abs(level - relative_db) < 0.25
            and overlap >= 0.12, "post-PCM interference level, bandwidth or overlap failed")
    params = dict(relative_key_down_db=relative_db, competitor_hz=round(float(frequency), 2),
                  competitor_wpm=wpm, competitor_message=message, competitor_starts_s=round(float(start), 4))
    qa = dict(competitor_peak_hz=round(float(peak), 2), competitor_relative_db=round(float(level), 2),
              competitor_in_passband_pct=round(float(retained) * 100, 3),
              target_key_down_time_overlapped_pct=round(float(overlap) * 100, 1),
              competitor_above_clean_parent_at_competitor_db=round(float(margin), 2))
    return mix_base + added, params, qa


def receiver_background(x, runs, frames, rng):
    """Crossfade genuine noise from this receiver's quiet intervals at its native rate."""
    starts = np.r_[0, runs[:, 1] * 8] + 12 * 8
    ends = np.r_[runs[:, 0] * 8, len(x)] - 12 * 8
    intervals = [(a, b) for a, b in zip(starts, ends) if b - a >= 24 * 8]
    require(len(intervals) >= 3, "too few receiver noise intervals")
    cross = 8 * 8
    theta = np.linspace(0, np.pi / 2, cross, endpoint=False)
    bed = np.zeros(frames + cross)
    pos = 0
    while pos < frames:
        a, b = intervals[rng.integers(len(intervals))]
        length = int(rng.integers(24 * 8, min(b - a, 120 * 8) + 1))
        start = int(rng.integers(a, b - length + 1))
        length = min(length, len(bed) - pos)
        piece = x[start:start + length]
        bed[pos:pos + cross] = bed[pos:pos + cross] * np.cos(theta) + piece[:cross] * np.sin(theta)
        bed[pos + cross:pos + length] = piece[cross:]
        pos += length - cross
    return bed[:frames]


def time_warp(x, pitch, runs, codes, wpm, variant, rng, receiver):
    """Warp the actual complex keying envelope, then remodulate on the original carrier."""
    anchors = np.r_[0, runs.ravel() * 8, len(x)].clip(0, len(x))
    require(np.all(np.diff(anchors) > 0), "source mark intersects crop boundary")
    gaps = np.diff(anchors)
    factors = np.ones(len(gaps))
    params = {}
    if "irregular" in variant:
        # Alternate modest positive and negative perturbations in random order. Keep each
        # mark within its original dot/dash class and each gap within its boundary class.
        depth = 0.19
        factors = 1 + rng.choice([-1, 1], len(gaps)) * rng.uniform(depth, depth + 0.09, len(gaps))
        factors[[0, -1]] = 1
        params["duration_perturbation_pct"] = [19, 28]
    if variant.startswith("slow") or variant == "fast":
        requested = int(rng.integers(8, 13) if variant.startswith("slow") else rng.integers(53, 65))
        factors *= wpm / requested
        params["nominal_wpm"] = requested
    target = np.r_[0, np.cumsum(gaps * factors)]
    source_t = np.arange(len(x))
    output_t = np.arange(round(target[-1]))
    input_at = np.interp(output_t, target, anchors)
    angular = 2 * np.pi * pitch / RATE
    # Use the recorded complex envelope, preserving the amplitudes, fades and key
    # shapes of each individual element. The taper includes the original filter tails.
    base = gaussian_filter1d(2 * x * np.exp(-1j * angular * source_t), 0.0016 * RATE)
    mask = np.zeros(len(x))
    for a, b in runs * 8:
        lo, hi = max(0, a - 16 * 8), min(len(x), b + 16 * 8)
        t = source_t[lo:hi]
        distance = np.maximum(a - t, t - b)
        weight = 0.5 + 0.5 * np.cos(np.pi * np.clip((distance - 5 * 8) / (11 * 8), 0, 1))
        mask[lo:hi] = np.maximum(mask[lo:hi], weight)
    warped = np.interp(input_at, source_t, base * mask)
    field = (warped * np.exp(1j * angular * output_t)).real
    # Fast key transitions produce wider sidebands; pass those through the actual
    # receive response. Retain the prefilter RMS level of the field component.
    received = receiver.filter(field)
    received *= np.sqrt(np.sum(field**2) / np.sum(received**2))
    result = received + receiver_background(x, runs, len(field), rng)
    predicted = target[1:-1].reshape(-1, 2) / 8
    actual_pitch = tone(result, pitch)
    require(abs(actual_pitch - pitch) <= 2, "pitch changed")
    actual = observed_marks(result, actual_pitch, codes, predicted)
    qa = dict(max_mark_edge_error_ms=round(float(np.max(abs(actual - predicted))), 2),
              pitch_delta_hz=round(float(actual_pitch - pitch), 2))
    return result, actual, params, qa


def render(r, c):
    require(r["usage"] == "development", "cohort requires a development parent")
    x = np.frombuffer(benchmark.clip_audio(benchmark.HERE, r, c), "<i2").astype(float)
    ch = r["channel"]
    receiver = Receiver(ch)
    m = c["measurements"]
    pitch = tone(x, m["tone_hz"])
    codes, words = measure.patterns(c["text"])
    runs = observed_marks(x, pitch, codes)
    check_boundaries(runs, codes, words)
    require(np.all(runs[0] > 0) and runs[-1, 1]*8 < len(x), "edge mark clipped")
    base_guide = edge_guide(runs, codes, pitch)
    original = measure.measure(x, RATE, c["text"], base_guide)
    require(original.get("snr_250hz_db", 0) >= 16 and receiver.low + 15 < pitch < receiver.high - 15,
            "insufficient clean reference or target outside receiver passband")
    parent = c["id"]
    short = sha256(parent.encode()).hexdigest()[:12]
    output = []
    weak_base = None
    for variant in VARIANTS:
        stem = "syn-" + short + "-" + variant
        # Pair the three relative levels and noise profiles with identical stochastic inputs.
        family = variant.split("-")[0]
        rng = np.random.default_rng(seed_for(parent + "/" + family))
        params, qa = {}, {}
        guide = base_guide
        if family == "qrm":
            db = {"qrm-m6db": -6, "qrm-0db": 0, "qrm-p6db": 6, "qrm-weak": 0}[variant]
            mix_base = weak_base if variant == "qrm-weak" else x
            sample, params, qa = competitor(x, mix_base, pitch, runs, receiver, db, rng)
            tags = ["qrm-added"]
            if variant == "qrm-weak":
                params["noise_control"] = "noise-4db"
                tags.append("noise-added")
        elif family == "noise":
            db = {"noise-4db": 4, "noise-0db": 0, "noise-m2db": -2}[variant]
            sample, params, qa = add_noise(x, receiver, guide, c["text"], db, rng)
            if variant == "noise-4db":
                weak_base = sample
            tags = ["noise-added"]
        else:
            sample, measured_runs, params, qa = time_warp(x, pitch, runs, codes, original["character_wpm"],
                                                          variant, rng, receiver)
            check_boundaries(measured_runs, codes, words)
            guide = edge_guide(measured_runs, codes, pitch)
            tags = ["speed-changed" if variant in ("slow", "fast") else "timing-varied"]
            if variant == "slow-irregular-noise":
                tags.append("speed-changed")
            if variant.endswith("-noise"):
                db = 1 if variant.startswith("slow") else 3
                sample, noise_params, noise_qa = add_noise(sample, receiver, guide, c["text"], db, rng)
                params.update(noise_params)
                qa.update(noise_qa)
                tags.append("noise-added")
        pcm, gain = rounded_pcm(sample)
        measurements = measure.measure(pcm, RATE, c["text"], guide)
        measurements["alignment"] = ("inherited-parent-mark-edges" if family in ("qrm", "noise")
                                     else "remeasured-warped-mark-edges")
        require(measurements["expected_marks"] == measurements["measured_marks"], "incomplete alignment")
        if "nominal_wpm" in params:
            require(abs(measurements["character_wpm"] - params["nominal_wpm"]) < 2.2, "speed not realized")
        if "irregular" in variant:
            require(measurements.get("element_jitter_pct", 0) > 10, "loose timing not realized")
        if "requested_snr_250hz_db" in params:
            require(abs(measurements["snr_250hz_db"] - params["requested_snr_250hz_db"]) <= 0.2
                    and abs(measurements["tone_hz"] - pitch) < 7, "target obscured or SNR out of tolerance")
        frames = len(pcm)
        mark_edges = [[round(a * 1000), round(b * 1000)] for group in guide["edges"] for a, b, _ in group]
        qa.update(pcm_peak=int(np.max(abs(pcm))), common_pcm_gain=round(float(gain), 9),
                  target_marks=len(runs), mark_edges_ms=mark_edges,
                  assignment="parent edges" if family in ("qrm", "noise")
                  else "all warped mark edges remeasured before additions")
        params.update(usable_passband_hz=[round(receiver.low, 2), round(receiver.high, 2)],
                      receiver_center_hz=round(receiver.center, 2), receiver_full_width_hz=receiver.width,
                      parent_pitch_hz=round(float(pitch), 2))
        derivation = dict(transform=variant, parent_clip_id=parent, parent_recording_id=r["id"],
                          parent_pcm_sha256=c["pcm_sha256"], capture_sha256=ch["capture_sha256"],
                          split_group=ch.get("split_group", ch["capture_sha256"]), parameters=params)
        ident = stem + "-0"
        clip = dict(id=ident, start_frame=0, end_frame=frames, pcm_sha256=benchmark.digest(pcm.tobytes()),
                    text=c["text"], activity=c["activity"], measurements=measurements, qa=qa)
        record = dict(id=stem, file=ident + ".wav", frames=frames, sample_rate=RATE, source=r["source"],
                      recorded_utc=r.get("recorded_utc"), frequency_khz=r.get("frequency_khz"), usage=r["usage"],
                      synthetic=True, derivation=derivation, conditions=["synthetic", *tags, variant],
                      clips=[clip])
        output.append((record, pcm))
    return output


def candidates(data):
    buckets = defaultdict(list)
    for r in data["recordings"]:
        ch = r.get("channel", {})
        if (r["usage"] != "development" or ch.get("filter_hz", 0) < 230 or "rf_hz" not in ch
                or not any(k in ch for k in ("taps", "filter_taps", "butterworth_order"))):
            continue
        for c in r["clips"]:
            m = c["measurements"]
            if (6 <= len(c["text"]) <= 24 and 16000 <= c["end_frame"]-c["start_frame"] <= 80000
                    and m.get("snr_250hz_db", 0) >= 17 and m["expected_marks"] == m["measured_marks"]
                    and m.get("element_jitter_pct", 100) < 9 and m.get("mark_level_span_db", 100) < 7):
                buckets[ch["capture_sha256"]].append((r, c))
    return [sorted(bucket, key=lambda rc: seed_for(rc[1]["id"])) for _, bucket in sorted(buckets.items())]


def generate(out, selecting):
    data = benchmark.corpus()
    if selecting:
        buckets = candidates(data)
    else:
        parents = (HERE / "parents.tsv").read_text().splitlines()
        index = {c["id"]: (r, c) for r in data["recordings"] for c in r["clips"]}
        buckets = [[index[p]] for p in parents]
    records, parents_used, texts = [], [], set()
    for bucket in buckets:
        selected, frequencies = 0, []
        for r, c in bucket:
            freq = r["channel"]["rf_hz"]
            if selecting and (c["text"] in texts or any(abs(old - freq) < 120 for old in frequencies)):
                continue
            try:
                items = render(r, c)
            except Rejected as exc:
                if not selecting:
                    raise
                continue
            for record, pcm in items:
                target = out / "audio" / record["file"]
                with wave.open(str(target), "wb") as stream:
                    stream.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
                    stream.writeframes(pcm.tobytes())
                record["sha256"] = benchmark.digest(target.read_bytes())
                benchmark.clip_audio(out, record, record["clips"][0])
                records.append(record)
            parents_used.append(c["id"])
            frequencies.append(freq)
            texts.add(c["text"])
            selected += 1
            if selecting and selected >= 5:
                break
        print(f"{len(parents_used)} parents, {len(records)} verified WAVs", flush=True)
    if not records:
        raise ValueError("No parent passed quality checks")
    data = dict(version=1, recordings=records)
    benchmark.validate(data)
    (out / "corpus.json").write_bytes((json.dumps(data, indent=2) + "\n").encode())
    (out / "parents.tsv").write_bytes(("\n".join(parents_used) + "\n").encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New destination, including audio/ and catalog")
    parser.add_argument("--select", action="store_true", help="Select a new cohort from current field catalog")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new destination")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        stage = Path(tmp) / "suite"
        (stage / "audio").mkdir(parents=True)
        generate(stage, args.select)
        stage.rename(args.output)


if __name__ == "__main__":
    main()
