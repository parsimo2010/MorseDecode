"""Compare frozen independent transcriptions, then deduplicate RF/time intervals."""

import argparse
import bisect
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from benchmarks.cw.measure import CODES
from .survey import CONTEXT, TILE, shift_letter


def read(path):
    with path.open(encoding='utf-8-sig') as stream:
        return list(map(json.loads, stream))


def aligned(first, second, window, hand_spacing=False):
    starts = [c['start'] for c in second]
    group = []
    previous = -1
    for a in first:
        if a['character'] not in CODES or a['start'] < .013 or a['end'] > window - .013:
            if group:
                yield group
                group = []
            continue
        unit = a['unit_s']
        allowance = min(.043, max(.012, .50 * unit))
        first_candidate = bisect.bisect_left(starts, a['start'] - allowance)
        last_candidate = bisect.bisect_right(starts, a['start'] + allowance)
        matches = []
        for j in range(first_candidate, last_candidate):
            b = second[j]
            if (a['pattern'] != b['pattern'] or b.get('pattern_agreement', 5) < 2
                    or b['end'] > window - .009 or b['start'] < .009):
                continue
            deltas = [abs(x[key] - y[key]) for x, y in zip(a['marks'], b['marks']) for key in ('start', 'end')]
            if max(deltas) <= allowance:
                matches.append((max(deltas), j, b))
        match = min(matches) if matches else None
        if group and (not match or match[1] != previous + 1 or
                      (not hand_spacing and group[-1][0]['word_end'] != group[-1][1]['word_end']) or
                      a['start'] - group[-1][0]['end'] > max(1.30, 10 * unit)):
            yield group
            group = []
        if match:
            previous = match[1]
            group.append((a, match[2]))
    if group:
        yield group


def supported(group):
    chars = len(group)
    a = [m for one, _ in group for m in one['marks']]
    b = [m for _, two in group for m in two['marks']]
    if (chars < 2 or len(a) < 5 or len({m['mark'] for m in a}) < 2 or
            sum(one['character'] not in 'EISTN' for one, _ in group) < max(1, chars * .17)):
        return False
    if np.mean([m['phase_hz'] <= 10 and m['timing_error'] < .50 for m in a]) < .68:
        return False
    contrast = [m.get('tone_to_reference_db', 10) for m in b]
    first_contrast = [m['contrast_db'] for m in a]
    if chars <= 3 and (min(first_contrast) < 5.3 or np.median(contrast) < 7.2):
        return False
    if np.median(first_contrast) < 8 or np.median(contrast) < 5.6:
        return False
    return True


def scoped_letters(row):
    left = row['key_start_s'] - row['start_s'] - .008
    right = row['key_end_s'] - row['start_s'] + .008
    return [c for c in row['letters'] if left <= c['start'] and c['end'] <= right]


def trials(packs, readers, early_shift=False):
    for folder in packs:
        frozen = readers / (folder.name + '-frozen.jsonl')
        if not frozen.exists():
            continue
        second = {r['id']: r for r in read(frozen)}
        corrected = defaultdict(float)
        for row in read(folder / 'first.jsonl'):
            if early_shift and folder.name.startswith('p'):
                # Early survey workers shared the first-pass list between drafts on a line.
                # Undo the accumulated trial-origin shifts. The WAVs themselves were unaffected.
                tile = int(row['key_start_s'] // TILE) * TILE
                origin = max(0, tile - CONTEXT)
                k = (tile, row['offset_hz'], row['sigma'])
                row['letters'] = [shift_letter(c, corrected[k]) for c in row['letters']]
                corrected[k] += row['start_s'] - origin
            if row['id'] in second:
                yield folder.name, row, second.pop(row['id'])
        if second:
            raise ValueError(f'Unmatched blind IDs for {folder.name}: {list(second)[:5]}')


def cut(row, group):
    absolute_start = row['start_s']
    first, last = group[0][0], group[-1][0]
    unit = float(np.median([one['unit_s'] for one, _ in group]))
    start = round((absolute_start + min(first['start'], group[0][1]['start']) - min(.025, .37 * unit)) * 8000) / 8000
    end = round((absolute_start + max(last['end'], group[-1][1]['end']) + min(.025, .37 * unit)) * 8000) / 8000
    text = ''.join(one['character'] + (' ' if one['word_end'] and i < len(group) - 1 else '')
                   for i, (one, _) in enumerate(group))
    edges = [[[round((a['start'] + b['start']) / 2 + absolute_start - start, 6),
               round((a['end'] + b['end']) / 2 + absolute_start - start, 6), a['mark']]
              for a, b in zip(one['marks'], two['marks'])] for one, two in group]
    clip = dict(id=row['id'], file=row['file'], capture_sha256=row['capture_sha256'],
                capture_sample_rate=48000, offset_hz=row['offset_hz'], contrast_db=row['contrast_db'],
                start_s=start, end_s=end, text=text, edges=edges, group_start_in_trial=first['start'],
                group_end_in_trial=last['end'], number_of_keyed_characters=len(group), estimate_wpm=round(1.2 / unit, 2))
    if 'third' in row:
        clip['review'] = row['third']
    return clip


def same_pattern(a, b, left, right):
    onset = lambda c: np.array([c['start_s'] + m[0] for g in c['edges'] for m in g
                                 if left <= c['start_s'] + m[0] <= right])
    one, two = onset(a), onset(b)
    if min(len(one), len(two)) < 4:
        return False
    timing = abs(one[:, None] - two)
    return np.mean(timing.min(0) < .014) >= .83 and np.mean(timing.min(1) < .014) >= .83


def third_agreements(trial, witnesses, manual):
    for mapping, reader in witnesses:
        best = next((r for r in reversed(manual) if mapping['range'] < len(r['ranges'])), None)
        if not best or abs(reader['frequency_hz'] - mapping['tone_hz']) > 12:
            continue
        data = best['ranges'][mapping['range']]['letters']
        offset = mapping['start_s'] - trial['start_s']
        for variant in [reader, *reader['alternatives']]:
            v = [shift_letter(c, offset) for c in variant['letters']]
            for c in v:
                c['pattern_agreement'] = c.get('envelope_support', 2)
                for mark in c['marks']:
                    mark['tone_to_reference_db'] = mark['contrast_db']
            hand = []
            for c in data:
                marks = [dict(m, phase_hz=abs(m.get('mark_frequency_hz', trial['tone_hz']) - trial['tone_hz']),
                              timing_error=0, contrast_db=m.get('tone_to_reference_db', 9.0)) for m in c['marks']]
                hand.append(dict(c, unit_s=variant['unit_s'], marks=marks))
            for group in aligned(hand, v, trial['end_s'] - trial['start_s'], hand_spacing=True):
                if supported(group):
                    yield group, dict(trial, third=dict(witness=mapping['id'], basis='manual marks independently checked on a retuned WAV',
                                                        word_spacing_evidence=best['notes']))


def reconcile(trial_rows, manual=None, third=None):
    manual = manual or {}
    third = third or {}
    decisions = {}
    proposed = []
    for pack, a, b in trial_rows:
        duration = a['end_s'] - a['start_s']
        if abs(a['offset_hz'] + 14888.6) < 2:
            groups = []
            reason = 'persistent carrier, visually verified without Morse key-up gaps'
        elif abs(b.get('measured_hz', a['tone_hz']) - a['tone_hz']) > 16:
            groups = []
            reason = 'the independent reader locked to a different tone'
        else:
            primary = scoped_letters(a)
            groups = [g for g in aligned(primary, b['letters'], duration) if supported(g)]
            for witness in manual.get(a['id'], []):
                for supplement in witness['ranges']:
                    # The frozen independent hand read can corroborate groups that the
                    # automatic read split. Match RF-reader marks first, then check its spacing.
                    checked = [g for g in aligned(primary, supplement['letters'], duration) if supported(g)]
                    groups.extend(checked)
            reason = 'no contiguous, frequency-supported agreement' if not groups else 'agreement pending overlap check'
        proposals = [(cut(a, g), g, a) for g in groups]
        if abs(a['offset_hz'] + 14888.6) >= 2:
            proposals.extend((cut(review, g), g, review) for g, review in
                             third_agreements(a, third.get(a['id'], []), manual.get(a['id'], [])))
        decisions[a['id']] = dict(id=a['id'], pack=pack, disposition=reason, retained=[], excluded=[])
        proposed.extend(proposals)
    accepted = []
    time_bins = defaultdict(list)
    ranked = sorted(proposed, key=lambda p: (-p[0]['number_of_keyed_characters'], 'third' not in p[2],
                                             -p[0]['contrast_db'], p[0]['id']))
    for row, group, trial in ranked:
        keys = range(int(row['start_s'] // 5), int(row['end_s'] // 5) + 1)
        duplicates = []
        for number in {i for key in keys for i in time_bins[key]}:
            existing = accepted[number]
            left, right = max(row['start_s'], existing['start_s']), min(row['end_s'], existing['end_s'])
            if right <= left:
                continue
            if abs(row['offset_hz'] - existing['offset_hz']) <= 24 or same_pattern(row, existing, left, right):
                duplicates.append(dict(trial=existing['id'], start_s=existing['start_s'], end_s=existing['end_s'],
                                       offset_hz=existing['offset_hz']))
        decision = decisions[row['id']]
        if duplicates:
            decision['excluded'].append(dict(start_s=row['start_s'], end_s=row['end_s'], text=row['text'],
                                             reason='overlapping same-carrier or coincident keyed copy', other=duplicates))
            # Keep supported edges of overlapping renders, with an empty guard at the new crop.
            run = []
            for item in [*group, None]:
                if item is not None:
                    lo = trial['start_s'] + min(item[0]['start'], item[1]['start']) - .026
                    hi = trial['start_s'] + max(item[0]['end'], item[1]['end']) + .026
                    if not any(min(hi, d['end_s']) > max(lo, d['start_s']) for d in duplicates):
                        run.append(item)
                        continue
                if supported(run):
                    ranked.append((cut(trial, run), run, trial))
                run = []
        else:
            for k in keys:
                time_bins[k].append(len(accepted))
            accepted.append(row)
            decision['retained'].append(dict(start_s=row['start_s'], end_s=row['end_s'], text=row['text']))
    for decision in decisions.values():
        if decision['retained']:
            decision['disposition'] = 'scored shared time-aligned copy'
        elif decision['excluded']:
            decision['disposition'] = 'overlapping or coincident copy'
    return sorted(accepted, key=lambda x: (x['start_s'], x['offset_hz'])), list(decisions.values())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('readers', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('packs', nargs='+', type=Path)
    p.add_argument('--early-shift', action='store_true')
    p.add_argument('--manual', nargs='*', type=Path, default=[])
    p.add_argument('--third', type=Path, nargs=2, metavar=('MAP', 'FROZEN'))
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manual = defaultdict(list)
    for name in args.manual:
        for row in read(name):
            manual[row['id']].append(row)
    third = defaultdict(list)
    if args.third:
        readers = {r['id']: r for r in read(args.third[1])}
        for row in read(args.third[0]):
            third[row['original_trial']].append((row, readers[row['id']]))
    accepted, decisions = reconcile(trials(args.packs, args.readers, args.early_shift), manual, third)
    for name, rows in [('drafts', accepted), ('dispositions', decisions)]:
        (args.output / (name + '.jsonl')).write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf8')
    print(f'{len(decisions)} trials with blind reads, {len(accepted)} distinct shared cuts')


if __name__ == '__main__':
    main()
