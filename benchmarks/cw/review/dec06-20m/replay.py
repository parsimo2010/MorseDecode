"""Verify the published December 6 rescan clips directly from the source IQ."""

import argparse
import gzip
import json
from pathlib import Path

from benchmarks.cw import benchmark
from morse_decode.wideband import Capture, sha256
from .publish import HERE, materialize, waveform


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('recordings', type=Path)
    p.add_argument('--format', choices=('raw', 'wav'))
    args = p.parse_args()
    data = benchmark.corpus()
    entries = {c['id']: (r, c) for r in data['recordings'] for c in r['clips']}
    sources = {}
    count = 0
    with gzip.open(HERE / 'decisions.jsonl.gz', 'rt', encoding='utf8') as stream:
        for d in map(json.loads, stream):
            if d['status'] != 'scored' or (args.format and not d['file'].endswith('.' + args.format)):
                continue
            parent, clip = entries[d['clip_id']]
            ch = parent['channel']
            name = ch['capture_file']
            if name not in sources:
                path = args.recordings / name
                if sha256(path) != ch['capture_sha256']:
                    raise ValueError(f'Unexpected native source file: {path}')
                sources[name] = Capture.open(path, mode='iq')
            filters = {k: ch[k] for k in ['tone_hz', 'filter_hz', 'filter_center_minus_signal_hz', 'method', 'shape']}
            pcm, _ = materialize(sources[name], args.recordings, d, filters, ch['gain'])
            if (benchmark.digest(waveform(pcm)) != parent['sha256'] or
                    pcm.tobytes() != benchmark.clip_audio(benchmark.HERE, parent, clip)):
                raise ValueError(f'PCM mismatch for {clip["id"]}')
            count += 1
    print(f'Verified {count} released WAVs directly from {len(sources)} IQ originals')


if __name__ == '__main__':
    main()
