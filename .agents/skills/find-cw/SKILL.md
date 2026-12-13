---
name: find-cw
description: Search receiver audio and wideband I/Q recordings for potential Morse signals, including weak, intermittent, very slow, fast, drifting and irregular CW. Prepare anonymous carrier WAVs and a separate source map for blind review-cw. Use for initial surveys and rescanning missed signals.
---

Use this before transcription. Work from the longest available original recordings. Hash and inventory the actual inputs, including short files and recording rollovers. Deduplicate byte-identical sources and previously rendered channels. Preserve incomplete files and record any excluded bytes. Avoid looking at transcripts, production decoder outputs and expected callsigns.

## Prepare the survey

Run from this skill directory with Python 3.10+, NumPy, SciPy and SoundFile. Use a fresh output folder outside the inputs. A folder scan reads files at its top level. A single input file also works. For large surveys, budget for many simultaneous 40 s channels at about 640 kB each, plus the wideband cache. Limit workers to available memory and storage throughput.

```sh
python scripts/find_cw.py INPUT inventory.json --inventory-only
python scripts/find_cw.py INPUT PACK --manifest inventory.json --workers 3 --verify-pcm --drift-pass
```

Inspect the manifest before the second command. Verify the rate, format, orientation, hardware center, converter offset and native sample count. Prefer metadata over assumptions. Specify ambiguous formats on the inventory command. A plain mono or stereo file defaults to receiver audio with separate channels. Use `--mode iq` for a WAV containing I then Q. Use `--mode cs16 --rate 48000` for interleaved, signed little-endian 16-bit raw I/Q or `--mode cf32 --rate 125000` for complex float32 little-endian raw. Supply `--center HZ` when known. Auto-recognition includes conventional Gqrx files, HDSDR RF WAV, 48 kHz HDSDR pcm16 RAW and single-tune SigMF. Verify 48 kHz independently before using the HDSDR RAW inference. For damaged compressed recordings, keep the original and record the hash and native sample clock of a verified PCM conversion.

Keep the same split for the whole passband at a given instant. Set `partition` entries as contiguous [start, exclusive end, name] in native frames before extraction, including all guard bands and reserved dates. If resampling across a split would mix partitions, cut at native boundaries first and retain the original offsets. For identical stereo audio, confirm sample equality before setting `streams` to [0]. Preserve both distinct channels. A complex I/Q pair has one stream.

## Detect candidates

Search the entire available recording. The helper uses overlapping time windows and neighboring frequency slices. It combines on/off modulation across several time scales, weak coherent lines, short-time spectral peaks and sloping tracks, and multi-second drifting bursts. It retries initial spectral candidates that fail a regular modulation test. The later searches assume no sending speed, dictionary or clean dit clock. Keep weak and irregular candidates in the review pack. The 0.95 burst threshold is an empirical starting point. Use a separate pack for a sensitivity study with changed settings.

For a thorough search include `--drift-pass`. It tries seven coherent drift rates between −0.9 and 0.9 Hz/s in overlapping four-second windows. It adds new channels only. Omitting the flag reproduces the original four searches. For a matched study use the same setting in the sensitivity check. Extra centers include noise and sidebands. Expect short, very weak transmissions and closely spaced senders to remain difficult.

Resume interrupted runs with the same inputs, manifest and settings. Confirm `blind/ready`, check `coverage.json` and inspect any missing or implausibly sparse frequency bands. Test with injected weak, intermittent, irregular and drifting carriers on separate copies when validating a new receiver. Include matched unmodified locations. A spectrum peak, a coverage count and a correct transcript measure different things. Report sensitivity and remaining blind spots.

## Check sensitivity on a receiver

Use `python scripts/check_sensitivity.py INPUT inventory.json check.json --workers 2 --drift-pass` with a new output path. For a source above 48 kHz, supply `--cache PACK` with its existing channelizer cache. Choose a representative source file or a folder of the registered originals. Only an explicitly designated `train` partition containing at least 40 seconds is eligible. Preserve existing test, development and guard regions. For a separate new study, designate a background for this purpose before measuring it. Set `--stations` to at most the usable slice bandwidth divided by 750 Hz. Four stations fit an 8 kHz mono recording.

The default grid spans 504 six- and 24-second probes, 3 through 96 WPM and −14 through +4 dB of nominal keyed power relative to an estimated 250 Hz noise band. It includes abrupt speed changes, erratic marks, uneven dashes, swinging timing, hesitation, fading and drift. No copies are written into the review queue. Compare `hit / trials` with `free_hit / free`, which excludes locations already occupied in the unchanged background. A hit means a proposal within 10 Hz, irrespective of whether the message is readable. The probes are a development diagnostic. Do not infer absolute completeness or use them as off-air labels.

## Hand off for blind review

Give each independent reader only `PACK/blind/audio` and the intended pitch of 700 Hz with allowance for small offsets and drift. Use `$review-cw` to derive literal timed copies independently, then reconcile. Keep `captures.json`, `tiles`, `survey.jsonl.gz`, prior references and all mappings with the coordinator. No labels, paths or receiver metadata belong in filenames or WAV headers. The stem hashes the bytes `8000/2/` followed by the mono 16-bit PCM. One alias may map to multiple source intervals.

For a survey row, the nominal tuning offset is `center + k/n` Hz and the actual offset includes the measured tone minus 700 Hz. Add the corrected source center only when the receiver mapping is known. The source time in seconds of review sample j is `(bounds[0] + 6*j)/48000`. Convert to the native sample clock using the source rate. Keep the disjoint core `tile` and padded `bounds` distinct. Deduplicate overlapping intervals using source, time, carrier and keyed evidence after both copies are frozen. Preserve uncertain attempts. Never infer silence or absence of CW from an empty or unverified window.

The coordinator can run `python scripts/locate.py PACK WAV_STEM SAMPLE_INDEX --tone HZ` with the measured pitch. Use a zero-based review sample index and the full hash or a unique prefix. The result lists all matching source locations. Search includes all complete native frames. A final incomplete 8 kHz interval shorter than one sample is rounded down in the WAV.
