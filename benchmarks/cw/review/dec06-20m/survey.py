"""Survey the December 6 20 m RF capture and prepare anonymous listening trials."""

import argparse
import hashlib
import json
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy import fft, ndimage, signal
from scipy.io import wavfile

from benchmarks.cw.benchmark import digest
from benchmarks.cw.measure import CODES
from morse_decode.wideband import Capture, sha256

RATE = 48000
GRID = 500
TILE = 16
CONTEXT = 2
CODE = {value: key for key, value in CODES.items()}
UNITS = np.geomspace(.016, .27, 119)


def header(path):
    with path.open('rb') as stream:
        raw = stream.read(216)

    def stamp(offset):
        y, m, _, d, h, minute, s, ms = struct.unpack_from('<8H', raw, offset)
        return datetime(y, m, d, h, minute, s, ms * 1000, tzinfo=timezone.utc).isoformat()

    return {'center_hz': struct.unpack_from('<I', raw, 76)[0],
            'start_utc': stamp(44), 'end_utc': stamp(60)}


def occupied(x):
    # Long integrations reveal carriers under noise. Shorter intervals preserve burst CW.
    best = np.zeros(12000)
    fine = np.arange(-24000, 24000, 4)
    levels = []
    for size, max_trigger, mean_trigger in [(12000, 7.0, 3.7), (3000, 7.5, 4.3)]:
        frames = x[:len(x) // size * size].reshape(-1, size)
        if not len(frames):
            continue
        z = fft.fftshift(fft.fft(frames * signal.windows.hann(size, sym=False).astype('f'), axis=1), axes=1)
        power = abs(z)**2
        blocks = np.array([block.mean(axis=0) for block in np.array_split(power, max(1, round(len(x) / RATE)))])
        step = 100 if size == 12000 else 25
        rough = blocks.reshape(len(blocks), -1, step).mean(axis=2)
        floor = np.repeat(ndimage.percentile_filter(rough, 28, size=(1, 5)), step, axis=1)
        floor = np.maximum(floor, np.median(floor) * .002 + 1e-30)
        peak = 10 * np.log10(np.maximum((blocks / floor).max(axis=0), 1e-12))
        mean = 10 * np.log10(np.maximum(blocks.mean(axis=0) / floor.mean(axis=0), 1e-12))
        freq = fft.fftshift(fft.fftfreq(size, 1 / RATE))
        score = np.maximum(peak - max_trigger, mean - mean_trigger)
        best = np.maximum(best, np.interp(fine, freq, score))
        levels.append(np.interp(fine, freq, peak))
    peaks = signal.find_peaks(best, height=.001, prominence=1.0, distance=6)[0]
    return [(float(fine[i]), round(float(max(row[i] for row in levels)), 2)) for i in peaks]


def measure_carrier(spectrum, rough_hz, duration, bins):
    width = round(15 * duration)
    center = round(rough_hz * duration)
    region = np.arange(center - width, center + width + 1)
    p = abs(spectrum[region % len(spectrum)]) ** 2
    k = region[np.argmax(ndimage.gaussian_filter1d(p, duration * 1.0))]
    return k / duration, fft.ifft(spectrum[(k + bins) % len(spectrum)])


def first_copy(base, sigma, level, prominence=1.50, fade_floor=0.0):
    t = np.arange(len(base)) / GRID
    smooth = ndimage.gaussian_filter1d(base, sigma)
    env = abs(smooth)
    sides = [abs(ndimage.gaussian_filter1d(base * np.exp(2j * np.pi * h * t), sigma))
             for h in (-188, -125, 125, 188)]
    noise = ndimage.median_filter(np.median(sides, axis=0), size=51) + 1e-12
    ticks = np.unique(np.r_[np.arange(0, len(base), 170), len(base) - 1])
    pairs = np.array([np.percentile(env[max(0, i - 550):i + 550], [18, 88]) for i in ticks])
    lo, hi = [np.interp(np.arange(len(base)), ticks, q) for q in pairs.T]
    mask = env > np.maximum.reduce([lo + level * (hi - lo), prominence * noise,
                                    fade_floor * ndimage.maximum_filter1d(hi, size=460)])
    mark_edges = np.flatnonzero(np.diff(mask.astype('i1'), prepend=0, append=0)).reshape(-1, 2)
    # Eliminate single-sample flicker before fitting the cadence.
    mark_edges = mark_edges[np.diff(mark_edges, axis=1)[:, 0] >= 6]
    if len(mark_edges) < 4:
        return []
    duration = np.diff(mark_edges, axis=1)[:, 0] / GRID
    gaps = np.r_[(mark_edges[1:, 0] - mark_edges[:-1, 1]) / GRID, 10.0]
    logs = np.log(duration[:, None] / UNITS)
    mark_cost = np.minimum(abs(logs), abs(logs - np.log(3)))
    glogs = np.log(gaps[:, None] / UNITS)
    gap_cost = np.minimum(abs(glogs), abs(glogs - np.log(3)))
    costs = np.minimum(mark_cost, .57) + .48 * np.minimum(gap_cost, .51)
    windows = ndimage.uniform_filter1d(costs, min(len(costs), 29), axis=0, mode='nearest')
    units = UNITS[np.argmin(windows, axis=1)]
    letters = []
    marks = []
    for (left, right), dur, gap, unit in zip(mark_edges, duration, gaps, units):
        mark = '-' if dur > 1.88 * unit else '.'
        lag = min(5, (right - left) // 2)
        phase = np.angle(np.vdot(smooth[left:right - lag], smooth[left + lag:right]))
        offset = abs(phase * GRID / (2 * np.pi * lag))
        snr = 20 * np.log10(np.mean(env[left:right]) / np.mean(noise[left:right]))
        marks.append(dict(mark=mark, start=left / GRID, end=right / GRID,
                          contrast_db=round(float(snr), 2), phase_hz=round(float(offset), 2),
                          timing_error=round(float(abs(np.log(dur / unit / (3 if mark == '-' else 1)))), 4)))
        if gap >= 1.9 * unit:
            pattern = ''.join(m['mark'] for m in marks)
            letters.append(dict(start=marks[0]['start'], end=marks[-1]['end'],
                                pattern=pattern, character=CODE.get(pattern, '#'), marks=marks,
                                unit_s=round(float(unit), 5), gap_after=float(gap), word_end=bool(gap >= 5.0 * unit)))
            marks = []
    return letters


def credible(letters):
    marks = [m for c in letters for m in c['marks']]
    if len(letters) < 2 or len(marks) < 5 or len({m['mark'] for m in marks}) < 2:
        return False
    return (np.median([m['phase_hz'] for m in marks]) < 10
            and np.median([m['contrast_db'] for m in marks]) >= 7.8
            and np.mean([m['timing_error'] < .45 for m in marks]) >= .68
            and np.mean([c['character'] != '#' for c in letters]) >= .77)


def groups(letters, lo, hi):
    run = []
    for c in letters:
        if run and c['start'] - run[-1]['end'] > max(1.38, 10 * run[-1]['unit_s']):
            yield run
            run = []
        if lo <= c['start'] < hi:
            run.append(c)
    if run:
        yield run


def survey_tile(capture, tile):
    start = max(0, tile - CONTEXT)
    stop = min(capture.frames, (tile + TILE + CONTEXT) * RATE)
    x = capture.read(start * RATE, stop)
    n = (len(x) + 95) // 96 * 96
    duration = n / RATE
    spectrum = fft.fft(x, n=n)
    bins = np.rint(fft.fftfreq(n // 96) * (n // 96)).astype(int)
    evidence = []
    chosen = []
    for hz0, contrast in occupied(x):
        hz, base = measure_carrier(spectrum, hz0, duration, bins)
        very_close = any(abs(hz - other['hz']) < 12 for other in evidence)
        trace = dict(hz=round(hz, 4), contrast_db=contrast, duplicate_peak=very_close, hypotheses=[])
        evidence.append(trace)
        if very_close:
            continue
        # Alternate widths find fast copy and copy buried under the unfiltered noise floor.
        modes = ((2.1, .43), (4.5, .44), (7.5, .45))
        for sigma, level in modes:
            letters = first_copy(base, sigma, level)
            min_s = .12 if tile == 0 else tile - start
            max_s = min(duration - .12, tile - start + TILE)
            for group in groups(letters, min_s, max_s):
                a, b = group[0]['start'], group[-1]['end']
                if not credible(group):
                    continue
                unit = float(np.median([c['unit_s'] for c in group]))
                if unit * GRID < 2.3 * sigma:
                    continue
                trace['hypotheses'].append([round(start + a, 3), round(start + b, 3), len(group), round(1.2 / unit, 2), sigma])
                if any(abs(hz - c['offset_hz']) < 12 and min(start + b, c['key_end_s']) -
                       max(start + a, c['key_start_s']) > .6 * min(b - a, c['key_end_s'] - c['key_start_s'])
                       for c in chosen):
                    continue
                chosen.append(dict(offset_hz=round(hz, 4), contrast_db=contrast, sigma=sigma,
                                   key_start_s=round(start + a, 6), key_end_s=round(start + b, 6),
                                   start_s=max(start, start + a - .34), end_s=min(start + duration, start + b + .34),
                                   wpm=round(1.2 / unit, 2), origin_s=start, letters=letters))
    return dict(tile_start_s=tile, analysis_start_s=start, analysis_end_s=stop / RATE,
                peaks=evidence), chosen


def make_trial(capture, folder, draft, digest_source, next_id):
    index = next_id + 1
    pitch = [715, 530, 825, 618, 906, 752, 665, 468, 786, 955, 575][index % 11]
    # Keep wide contextual review renders. Final receiver parameters vary independently.
    width = 460
    ident = hashlib.sha256(f'{digest_source}:{index}:{draft["start_s"]:.6f}'.encode()).hexdigest()[:12]
    left = round(draft['start_s'] * 8000)
    right = min(capture.frames // 6, round(draft['end_s'] * 8000))
    pcm, _ = render(capture, left / 8000, right / 8000, draft['offset_hz'], pitch, width, 0, 4, 'butterworth')
    wavfile.write(folder / (ident + '.wav'), 8000, pcm)
    offset = draft.pop('origin_s') - left / 8000
    draft['letters'] = [shift_letter(letter, offset) for letter in draft['letters']]
    return dict(draft, id=ident, file=capture.path.name, capture_sha256=digest_source, tone_hz=pitch,
                start_s=left / 8000, end_s=right / 8000, trial_sha256=digest((folder / (ident + '.wav')).read_bytes()))


def shift_letter(letter, offset):
    def shifted(event):
        return dict(event, start=round(event['start'] + offset, 6), end=round(event['end'] + offset, 6))

    return dict(shifted(letter), marks=[shifted(mark) for mark in letter['marks']])


def render(capture, start, end, hz, pitch, width, shift, shape, method, gain=None):
    """Render with context and a sample grid anchored at the start of the original."""
    rate = capture.sample_rate
    first, last = round(start * 8000), round(end * 8000)
    left = max(0, first - 1600)
    right = min(capture.frames, round((last + 1600) * rate / 8000))
    source_first = round(left * rate / 8000)
    x = capture.read(source_first, right)
    # An FFT translation makes chunked renders economical even at 10 MSPS.
    length = 2 * ((len(x) * 8000 + rate - 1) // rate + 1600)
    n = round(length * rate / 8000)
    spectrum = fft.fft(x, n=n)
    omega = fft.fftfreq(length, 1 / 8000)
    bins = np.rint(omega * length / 8000).astype(int)
    center_bin = round((hz + shift) * n / rate)
    center_hz = center_bin * rate / n
    base = fft.ifft(spectrum[(center_bin + bins) % n]) * (length / n)
    if method == 'butterworth':
        response = 1 / np.sqrt(1 + (abs(omega) / (width / 2)) ** (2 * shape))
        filtered = fft.ifft(fft.fft(base) * response)
    else:
        taps = signal.firwin(shape, width / 2, fs=8000, window=method)
        filtered = signal.fftconvolve(base, taps, mode='same')
    audio_time = np.arange(first - left, last - left) / 8000
    audio = (filtered[first - left:last - left] * np.exp(2j * np.pi * (pitch + center_hz - hz) * audio_time)).real
    if gain is None:
        gain = 29000 / max(np.max(abs(audio)), 1e-12)
    return np.rint(audio * gain).clip(-32768, 32767).astype('<i2'), float(gain)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--start', type=int, default=0)
    parser.add_argument('--stop', type=int)
    args = parser.parse_args()
    capture = Capture.open(args.input, mode='iq')
    if capture.sample_rate != RATE:
        parser.error('Expected 48 ksample/s IQ')
    source = dict(header(args.input), file=args.input.name, sample_rate=RATE, frames=capture.frames,
                  sha256=sha256(args.input), format='signed 16-bit PCM I,Q')
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'source.json').write_text(json.dumps(source, indent=2) + '\n', encoding='utf8')
    trials = args.output / 'blind'
    trials.mkdir()
    pitches = {}
    stop = min(args.stop or capture.frames // RATE + 1, capture.frames // RATE + 1)
    with ThreadPoolExecutor(args.workers) as executor, (args.output / 'coverage.jsonl').open('w') as ledger, \
            (args.output / 'first.jsonl').open('w') as copies:
        for evidence, drafts in executor.map(lambda tile: survey_tile(capture, tile), range(args.start, stop, TILE)):
            print(json.dumps(evidence), file=ledger, flush=True)
            for draft in drafts:
                row = make_trial(capture, trials, draft, source['sha256'], len(pitches))
                pitches[row['id']] = row['tone_hz']
                print(json.dumps(row), file=copies, flush=True)
            print(evidence['tile_start_s'], len(evidence['peaks']), len(drafts), len(pitches), flush=True)
    (args.output / 'pitches.json').write_text(json.dumps(pitches) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
