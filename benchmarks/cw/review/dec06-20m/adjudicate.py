"""Apply documented mark-preserving crops, joins and spacing decisions."""

import argparse
import json
import re
from pathlib import Path

from benchmarks.cw.measure import patterns
from .agree import read
from .publish import write_jsonl


def apply(rows, decisions):
    for edit in decisions:
        selected = []
        for time in edit['cuts']:
            matches = [r for r in rows if r['id'] == edit['trial'] and abs(r['start_s'] - time) < .008]
            if len(matches) != 1:
                raise ValueError(f'Expected one agreed cut for {edit["trial"]} at {time}')
            selected.extend(matches)
        prior = [r['text'] for r in selected]
        first, last = selected[0], selected[-1]
        edges = [[[a + r['start_s'] - first['start_s'], b + r['start_s'] - first['start_s'], mark]
                  for a, b, mark in c] for r in selected for c in r['edges']]
        low, high = edit.get('characters', [0, len(edges)])
        edges = edges[low:high]
        observed = [''.join(m[2] for m in c) for c in edges]
        if observed != patterns(edit['text'])[0]:
            raise ValueError(f'Adjudication changes a mark in {edit["trial"]}: {prior}')
        start = round((first['start_s'] + edges[0][0][0] - .02) * 8000) / 8000 if low else first['start_s']
        end = round((first['start_s'] + edges[-1][-1][1] + .02) * 8000) / 8000
        if high == sum(len(r['edges']) for r in selected):
            end = last['end_s']
        shift = first['start_s'] - start
        adjusted = [[[round(a + shift, 6), round(b + shift, 6), m] for a, b, m in c] for c in edges]
        assert len(adjusted) == len(re.findall(r'<[^>]+>|[^ ]', edit['text']))
        new = dict(first, start_s=start, end_s=end, text=edit['text'], edges=adjusted,
                   number_of_keyed_characters=len(adjusted), adjudication=dict(previous_copies=prior, **edit))
        for row in selected:
            rows.remove(row)
        rows.append(new)
    return sorted(rows, key=lambda r: (r['start_s'], r['offset_hz'], r['id']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('agreements', type=Path)
    parser.add_argument('edits', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    write_jsonl(args.output, apply(read(args.agreements), json.loads(args.edits.read_text(encoding='utf8'))))


if __name__ == '__main__':
    main()
