"""Retry weak, slow and extended carrier tracks from an HDSDR survey ledger."""

import argparse
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from scipy import fft

from morse_decode.wideband import Capture
from .survey import (GRID, RATE, TILE, credible, first_copy, groups, make_trial,
                     measure_carrier)


MODES = ((1.75, .48, 2.6, .28), (3.3, .47, 2.5, .26),
         (6.0, .47, 2.0, .24), (10.0, .49, 1.8, .28))


def tracks(ledgers):
    for scan in ledgers:
        with scan.open() as stream:
            for tile in map(json.loads, stream):
                for peak in tile['peaks']:
                    if peak['duplicate_peak'] or peak['contrast_db'] < 7.8:
                        continue
                    t = tile['tile_start_s'] // 40 * 40
                    yield t, peak['hz'], peak['contrast_db']


def score(chars):
    marks = [m for c in chars for m in c['marks']]
    diversity = sum(c['character'] not in '#EISTN' for c in chars) / len(chars)
    stable = np.mean([m['phase_hz'] <= 7 and m['timing_error'] <= .39 for m in marks])
    strength = np.median([m['contrast_db'] for m in marks])
    return float(diversity), float(stable), float(strength)


def analyze(capture, tile, candidates):
    start = max(0, tile - 3)
    stop = min(capture.frames, (tile + 43) * RATE)
    x = capture.read(start * RATE, stop)
    n = (len(x) + 95) // 96 * 96
    duration = n / RATE
    spectrum = fft.fft(x, n=n)
    bins = np.rint(fft.fftfreq(n // 96) * (n // 96)).astype(int)
    filtered = []
    accepted = []
    ledger = []
    for rough, contrast in sorted(candidates, key=lambda pair: (-pair[1], pair[0])):
        if any(abs(rough - h) <= 19 for h in filtered):
            continue
        hz, base = measure_carrier(spectrum, rough, duration, bins)
        if any(abs(hz - h) <= 17 for h in filtered):
            continue
        filtered.append(hz)
        drafts = []
        for sigma, level, prominence, floor in MODES:
            letters = first_copy(base, sigma, level, prominence, floor)
            for chars in groups(letters, max(.16, tile - start), min(duration - .16, tile - start + 40)):
                if not credible(chars):
                    continue
                a, b = chars[0]['start'], chars[-1]['end']
                unit = float(np.median([c['unit_s'] for c in chars]))
                diversity, stable, strength = score(chars)
                if (unit * GRID < 2.6 * sigma or diversity < .20 or stable < .69
                        or (len(chars) < 4 and strength < 10.2) or unit <= .0165):
                    continue
                grade = len(chars) ** .6 * (diversity + .28) * stable
                drafts.append((grade, sigma, a, b, unit, letters, [diversity, stable, strength]))
        spans = []
        for grade, sigma, a, b, unit, letters, metrics in sorted(drafts, key=lambda row: -row[0]):
            if any(min(b, y) - max(a, x) > .60 * min(b - a, y - x) for x, y in spans):
                continue
            spans.append((a, b))
            margin = .38
            accepted.append(dict(offset_hz=round(hz, 4), contrast_db=contrast, sigma=sigma,
                                 key_start_s=round(start + a, 6), key_end_s=round(start + b, 6),
                                 start_s=max(start, start + a - margin),
                                 end_s=min(stop / RATE, start + b + margin),
                                 origin_s=start, wpm=round(1.2 / unit, 2), letters=[dict(c, marks=[m.copy() for m in c['marks']])
                                 for c in letters if a - margin <= c['start'] and c['end'] <= b + margin],
                                 measures=metrics))
        ledger.append(dict(offset_hz=round(hz, 4), contrast_db=contrast, spans=spans))
    return dict(tile_start_s=tile, selected=ledger), accepted


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('packs', nargs='+', type=Path)
    p.add_argument('--workers', type=int, default=7)
    p.add_argument('--min-tile', type=int, default=0)
    p.add_argument('--max-tile', type=int)
    args = p.parse_args()
    source_hash = json.loads((args.packs[0] / 'source.json').read_text())['sha256']
    capture = Capture.open(args.input, mode='iq')
    by_tile = defaultdict(list)
    for t, h, contrast in tracks([folder / 'coverage.jsonl' for folder in args.packs]):
        if args.min_tile <= t and (args.max_tile is None or t < args.max_tile):
            by_tile[t].append((h, contrast))
    args.output.mkdir(parents=True, exist_ok=True)
    trials = args.output / 'blind'
    trials.mkdir()
    pitches = {}
    with ThreadPoolExecutor(args.workers) as pool, (args.output / 'coverage.jsonl').open('w') as coverage, \
            (args.output / 'first.jsonl').open('w') as copies:
        for evidence, drafts in pool.map(lambda t: analyze(capture, t, by_tile[t]), sorted(by_tile)):
            print(json.dumps(evidence), file=coverage, flush=True)
            for draft in drafts:
                row = make_trial(capture, trials, draft, source_hash, 10000 + args.min_tile * 100 + len(pitches))
                pitches[row['id']] = row['tone_hz']
                print(json.dumps(row), file=copies, flush=True)
            print(evidence['tile_start_s'], len(evidence['selected']), len(drafts), len(pitches), flush=True)
    (args.output / 'pitches.json').write_text(json.dumps(pitches) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
