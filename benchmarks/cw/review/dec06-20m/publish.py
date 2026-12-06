"""Make replayable field entries and measure the final physically filtered audio."""

import argparse
import gzip
import io
import json
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scipy import ndimage, signal
from scipy.io import wavfile

from benchmarks.cw import benchmark, measure
from morse_decode.wideband import Capture
from .agree import read, same_pattern
from .survey import render

HERE = Path(__file__).resolve().parent
EVIDENCE = 'benchmarks/cw/review/dec06-20m/decisions.jsonl.gz'


def write_jsonl(path, rows):
    raw = ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows).encode()
    path.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0) if path.suffix == '.gz' else raw)


def waveform(pcm):
    stream = io.BytesIO()
    wavfile.write(stream, 8000, pcm)
    return stream.getvalue()


def activity(text, clip_id):
    words = text.split()
    for term, kind in [('POTA', 'pota'), ('SKCC', 'club-calling'), ('SOTA', 'sota'),
                       ('TEST', 'contest'), ('CQ', 'general-calling')]:
        if term in words:
            return dict(type=kind, basis='transcript', evidence=clip_id)
    return dict(type='unknown', basis='acoustic-review', evidence=EVIDENCE + '#' + clip_id)


def receiver(row, index, other=None):
    pitch = [475, 540, 605, 665, 730, 790, 855, 915, 960][index % 9]
    width = [165, 245, 325, 410, 515, 620, 755, 195, 280, 365, 460][index % 11]
    estimated = row.get('estimate_wpm', 25)
    if estimated > 44:
        width = max(width, 310)
    shift = width * [-.19, .12, .24, -.09, 0, -.26, .17, -.13][index % 8]
    method = ['butterworth', 'hamming', 'butterworth', 'hann', 'butterworth', 'blackman'][index % 6]
    shape = [2, 3, 4, 6, 7][index % 5] if method == 'butterworth' else [135, 201, 301, 385][index % 4]
    if other:
        delta = other['offset_hz'] - row['offset_hz']
        width = max(width, round(abs(delta) * 1.55 + 70))
        shift = .48 * delta
        # Keep target and naturally overlapping station inside the live automatic pitch range.
        pitch = round(700 - delta / 2 + [-18, 6, 18][index % 3])
    return dict(tone_hz=pitch, filter_hz=width, filter_center_minus_signal_hz=round(shift, 3),
                method=method, shape=shape)


def marks(row):
    return np.asarray([(row['start_s'] + a, row['start_s'] + b) for group in row['edges'] for a, b, _ in group])


def neighbor_pairs(rows):
    active = defaultdict(list)
    peers = defaultdict(list)
    for row in rows:
        keys = range(int(row['start_s'] // 2), int(row['end_s'] // 2) + 1)
        for index in {i for k in keys for i in active[k]}:
            other = rows[index]
            dist = abs(row['offset_hz'] - other['offset_hz'])
            if row['file'] != other['file'] or not 43 <= dist <= 430:
                continue
            left, right = max(row['start_s'], other['start_s']), min(row['end_s'], other['end_s'])
            if right - left < .14 or same_pattern(row, other, left, right):
                continue
            am, bm = marks(row), marks(other)
            length = np.maximum(0, np.minimum(am[:, None, 1], bm[:, 1]) - np.maximum(am[:, None, 0], bm[:, 0]))
            if length.sum() < .080 or (length > .013).sum() < 2:
                continue
            for a, b, bounds in [(row, other, bm), (other, row, am)]:
                key = (a['id'], a['start_s'])
                peers[key].append(dict(offset_hz=b['offset_hz'], trial=b['id'], overlap_key_down_s=round(float(length.sum()), 4),
                                       key_intervals_s=bounds.tolist(), basis='independently transcribed nearby station'))
        for k in keys:
            active[k].append(row['_index'])
    return peers


def confirm_neighbor(pcm, target, other, row, pitch):
    """Check the rival survives in the final PCM and is visible during target pauses."""
    rival = pitch + other['offset_hz'] - row['offset_hz']
    if not 400 <= rival <= 1000:
        return None
    fs = 8000
    frame = min(1024, len(pcm))
    freq, time, s = signal.stft(pcm.astype(float), fs, nperseg=frame, noverlap=frame * 15 // 16, nfft=4096)
    power = abs(s) ** 2
    target_bin, rival_bin = [np.flatnonzero(abs(freq - f) <= 6) for f in (pitch, rival)]
    control = np.flatnonzero((abs(freq - rival) >= 23) & (abs(freq - rival) <= 64) & (abs(freq - pitch) > 23))
    tone = [power[b].max(axis=0) for b in (target_bin, rival_bin)]
    floor = np.median(power[control], axis=0) + 1e-12
    window = time + row['start_s']
    rival_down = np.zeros(len(time), dtype=bool)
    for start, end in other['key_intervals_s']:
        rival_down |= (start <= window) & (window <= end)
    target_down = np.zeros(len(time), dtype=bool)
    for start, end in marks(row):
        target_down |= (start <= window) & (window <= end)
    if (rival_down & target_down).sum() < 4:
        return None
    margin = float(np.median(10 * np.log10((tone[1][rival_down] + 1e-12) / floor[rival_down])))
    relative = float(10 * np.log10((np.median(tone[1][rival_down]) + 1e-12) /
                                   (np.median(tone[0][target_down]) + 1e-12)))
    if margin < 7 or relative < -24:
        return None
    distance = other['offset_hz'] - row['offset_hz']
    ch = target
    filter_offset = distance - ch['filter_center_minus_signal_hz']
    if abs(filter_offset) > ch['filter_hz'] / 2:
        return None
    return dict(other, tone_hz=round(rival, 2), in_passband=True,
                rival_above_local_spectrum_db=round(margin, 2), rival_relative_to_target_db=round(relative, 2))


def confirm_reviewed_line(pcm, filters, row, sighting, pitch):
    """Verify a visually distinct line with a measurement on the published waveform."""
    delta, tolerance = sighting['delta_hz'], sighting['search_radius_hz']
    center = pitch + delta
    if (abs(delta - filters['filter_center_minus_signal_hz']) + tolerance > filters['filter_hz'] / 2
            or not 400 <= center - tolerance <= center + tolerance <= 1000):
        return None
    frame = min(1280, len(pcm))
    freq, time, z = signal.stft(pcm.astype(float), 8000, nperseg=frame,
                               noverlap=frame * 15 // 16, nfft=4096)
    power = abs(z)**2
    rival, target = [power[band].max(axis=0) for band in
                     [abs(freq - center) <= tolerance, abs(freq - pitch) <= 7]]
    ref = (abs(freq - center) >= tolerance + 16) & (abs(freq - center) <= tolerance + 49) & (abs(freq - pitch) > 26)
    background = np.median(power[ref], axis=0) + 1e-12
    down = np.zeros(len(time), dtype=bool)
    for g in row['edges']:
        for start, end, _ in g:
            down |= (start <= time) & (time <= end)
    contrast = 10 * np.log10((rival + 1e-12) / background)
    level = np.median(target[down])
    overlap = down & (contrast >= 9) & (rival >= level / 100)
    if overlap.sum() < 5:
        return None
    return dict(sighting, in_passband=True, tone_hz=round(center, 2),
                overlap_key_down_s=round(float(overlap.sum() * (time[1] - time[0])), 4),
                rival_above_local_spectrum_db=round(float(np.median(contrast[overlap])), 2),
                rival_relative_to_target_db=round(float(10 * np.log10(np.median(rival[overlap]) / level)), 2))


def make_source(row, capture, sources, previous):
    source = sources.get(row['file'])
    if source:
        return dict(start_utc=source['start_utc'], center_hz=source['center_hz'],
                    receiver='Xiegu G7250 / HDSDR', antenna='attic EFHW', band='20m',
                    split_group='hdsdr-20261206-20m')
    known = previous.get(row['file'], {})
    return dict(start_utc=capture.recorded_utc, center_hz=row['center_hz'],
                receiver=known.get('receiver', 'Gqrx'), antenna=known.get('antenna', 'attic EFHW'),
                band=row.get('band', known.get('band', 'unspecified')),
                split_group=row.get('split_group', known.get('split_group', row['file'])))


def blocking_interval(existing, row):
    for a, b, frequency in existing:
        if (frequency is None or abs(frequency - row['offset_hz']) <= 24) and min(b, row['end_s']) > max(a, row['start_s']):
            return [a, b, frequency]
    return None


def gqrx_render(capture_dir, row, filters, gain=None):
    from .gqrx_render import render as replay_gqrx
    return replay_gqrx(capture_dir, row, filters, gain)


def materialize(capture, capture_dir, row, filters, gain=None):
    if row['file'].endswith('.raw'):
        return gqrx_render(capture_dir, row, filters, gain)
    return render(capture, row['start_s'], row['end_s'], row['offset_hz'], filters['tone_hz'], filters['filter_hz'],
                  filters['filter_center_minus_signal_hz'], filters['shape'], filters['method'], gain)


def on_off_contrast(pcm, pitch, groups):
    t = np.arange(len(pcm)) / 8000
    base = signal.resample_poly(pcm * np.exp(-2j * np.pi * pitch * t), 1, 8)
    mark_list = [(a, b, mark) for c in groups for a, b, mark in c]
    unit = np.median([(b - a) / (1 if mark == '.' else 3) for a, b, mark in mark_list])
    envelope = abs(ndimage.gaussian_filter1d(base, np.clip(1000 * unit / 7, 2.4, 10)))

    def interiors(intervals):
        values = []
        for a, b in intervals:
            left, right = round(1000 * a), round(1000 * b)
            ext = min(15, (right - left) // 4)
            if right - left - 2 * ext >= 3:
                values.append(np.median(envelope[left + ext:right - ext]))
        return values

    on = interiors([(a, b) for a, b, _ in mark_list])
    off = interiors([(a[1], b[0]) for a, b in zip(mark_list, mark_list[1:])])
    if not on or not off:
        return 0.0
    return round(float(20 * np.log10((np.median(on) + 1e-12) / (np.median(off) + 1e-12))), 2)


def main():
    from benchmarks.cw.find_candidates import catalog_intervals

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('recordings', type=Path)
    p.add_argument('source', type=Path)
    p.add_argument('output', type=Path)
    p.add_argument('agreements', type=Path, nargs='+')
    p.add_argument('--publish', action='store_true')
    p.add_argument('--qrm', type=Path)
    args = p.parse_args()
    data = benchmark.corpus()
    source = json.loads(args.source.read_text(encoding='utf8'))
    captures = {}
    masks = {}
    previous = {r['channel']['capture_file']: r['channel'] for r in data['recordings'] if 'channel' in r}
    rows = sorted([row for path in args.agreements for row in read(path)],
                  key=lambda r: (r['file'], r['start_s'], r['offset_hz'], r['id']))
    for i, row in enumerate(rows):
        row['_index'] = i
    peers = neighbor_pairs(rows)
    sightings = defaultdict(list)
    if args.qrm:
        for witness in read(args.qrm):
            sightings[witness['id']].append(witness)
    args.output.mkdir(parents=True, exist_ok=True)
    new = []
    for i, row in enumerate(rows):
        file = row['file']
        if file not in captures:
            cap = Capture.open(args.recordings / file, mode='iq')
            captures[file] = cap
            masks[file] = catalog_intervals(data['recordings'], cap, row['capture_sha256'])
        cap = captures[file]
        clash = blocking_interval(masks[file], row)
        if clash:
            new.append(dict(trial=row['id'], source=file, status='overlap with previously scored excerpt', overlap=clash,
                            start_s=row['start_s'], end_s=row['end_s'], offset_hz=row['offset_hz']))
            continue
        meta = make_source(row, cap, {source['file']: source}, previous)
        neighbors = sorted(peers[(row['id'], row['start_s'])], key=lambda n: -n['overlap_key_down_s'])
        visual = next((r for r in sightings[row['id']] if abs(r['start_s'] - row['start_s']) < .035), None)
        if 'filter_hz' in row:
            filters = {k: row[k] for k in ['tone_hz', 'filter_hz', 'filter_center_minus_signal_hz', 'method', 'shape']}
        else:
            peer = neighbors[0] if neighbors else None
            if visual:
                peer = {'offset_hz': row['offset_hz'] + visual['delta_hz']}
            filters = receiver(row, i, peer)
        if 'wav' in row:
            wav = Path(row['wav']).read_bytes()
            rate, pcm = wavfile.read(io.BytesIO(wav))
            if rate != 8000 or pcm.dtype != np.dtype('<i2') or pcm.ndim != 1:
                raise ValueError(f'Unexpected staged receiver format for {row["id"]}')
            gain = row['pcm_gain']
        else:
            pcm, gain = materialize(cap, args.recordings, row, filters, row.get('gain'))
            wav = waveform(pcm)
        if 'wav_sha256' in row and benchmark.digest(wav) != row['wav_sha256']:
            raise ValueError(f'Final render differs from the reviewed WAV for {row["id"]}')
        pitch = filters['tone_hz']
        guide = dict(edges=row['edges'], pitch=pitch, relative=True)
        measured = measure.measure(pcm, 8000, row['text'], guide)
        if measured['alignment'] != 'reviewed-marks' or measured['measured_marks'] != measured['expected_marks']:
            raise ValueError(f'Unreplayable reference guide {row["id"]}: {measured}')
        key_contrast = on_off_contrast(pcm, measured['tone_hz'], row['edges'])
        if not file.endswith('.raw') and key_contrast < 4.3:
            info = dict(row, status='insufficient on-carrier contrast between reviewed marks and gaps',
                        key_up_down_contrast_db=key_contrast)
            info.pop('_index')
            new.append(info)
            continue
        qrm = [h for n in neighbors if (h := confirm_neighbor(pcm, filters, n, row, measured['tone_hz']))]
        if visual and (verified := confirm_reviewed_line(pcm, filters, row, visual, measured['tone_hz'])):
            if not any(abs(h['tone_hz'] - verified['tone_hz']) < 15 for h in qrm):
                qrm.append(verified)
        if row.get('qrm'):
            qrm.extend(row['qrm'] if isinstance(row['qrm'], list) else [row['qrm']])
        first = round(row['start_s'] * cap.sample_rate)
        end = round(row['end_s'] * cap.sample_rate)
        rec_id = ('gqrx-rescan-' if cap.path.suffix == '.raw' else 'hdsdr-20m-') + row['id'] + '-' + str(round(row['start_s'] * 8000))
        clip_id = rec_id + '-0'
        center = meta['center_hz']
        rf = round(center + row['offset_hz'], 4)
        utc = datetime.fromisoformat(meta['start_utc']) + timedelta(seconds=row['start_s'])
        ch = dict(capture_file=file, capture_sha256=row['capture_sha256'], capture_mode='iq',
                  capture_center_hz=center, capture_sample_rate=cap.sample_rate, capture_start_frame=first,
                  capture_end_frame=end, render_start_capture_seconds=row['start_s'], render_end_capture_seconds=row['end_s'],
                  offset_hz=row['offset_hz'], rf_hz=rf, review_trial=row['id'], renderer='rf-rescan-dec06-v1',
                  receiver=meta['receiver'], antenna=meta['antenna'], band=meta['band'], split_group=meta['split_group'],
                  **filters, gain=gain)
        if 'render_recipe' in row:
            ch['render_recipe'] = row['render_recipe']
        if filters['method'] == 'butterworth':
            ch['butterworth_order'] = filters['shape']
        else:
            ch.update(filter_taps=filters['shape'], filter_window=filters['method'])
        if qrm:
            ch['qrm_evidence'] = qrm
        recorded = dict(id=rec_id, file=rec_id + '.wav', source=f'{meta["receiver"]}, {meta["antenna"]}',
                        usage='development', recorded_utc=utc.isoformat(timespec='milliseconds').replace('+00:00', 'Z'),
                        frequency_khz=round(rf / 1000, 7), sample_rate=8000, frames=len(pcm), sha256=benchmark.digest(wav),
                        activity_context=dict(type='mixed-band-activity', source=EVIDENCE), channel=ch, clips=[])
        clip = dict(id=clip_id, text=row['text'], start_frame=0, end_frame=len(pcm),
                    pcm_sha256=benchmark.digest(pcm.tobytes()), measurements=measured, activity=activity(row['text'], clip_id))
        if qrm:
            clip['conditions'] = ['qrm']
        recorded['clips'].append(clip)
        data['recordings'].append(recorded)
        info = dict(row, clip_id=clip_id, status='scored', channel=ch, measurements=measured,
                    pitch_hz=measured['tone_hz'], pcm_sha256=clip['pcm_sha256'], key_up_down_contrast_db=key_contrast)
        info.pop('_index')
        info.pop('wav', None)
        new.append(info)
        if args.publish:
            (benchmark.HERE / benchmark.audio_path(clip)).write_bytes(wav)
    benchmark.validate(data)
    print(f'{sum(r["status"] == "scored" for r in new)} scored of {len(new)} proposed passages; '
          f'{sum(bool(r.get("channel", {}).get("qrm_evidence")) for r in new)} with verified QRM')
    write_jsonl(args.output / 'staged.jsonl', new)
    if args.publish:
        write_jsonl(HERE / 'decisions.jsonl.gz', new)
        benchmark.CATALOG.write_text(json.dumps(data, indent=2) + '\n', encoding='utf8')


if __name__ == '__main__':
    main()
