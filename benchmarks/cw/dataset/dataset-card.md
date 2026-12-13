---
pretty_name: Off-air CW survey and timed Morse references
license: other
language:
- en
tags:
- audio
- morse-code
- cw
- amateur-radio
- automatic-speech-recognition
configs:
- config_name: clips
  default: true
  data_files:
  - split: train
    path: "clips/train/*.parquet"
  - split: validation
    path: "clips/validation/*.parquet"
  - split: test
    path: "clips/test/*.parquet"
  - split: guard
    path: "clips/guard/*.parquet"
  - split: original_holdout
    path: "clips/original_holdout/*.parquet"
- config_name: windows
  data_files:
  - split: train
    path: "windows/train/*.parquet"
  - split: validation
    path: "windows/validation/*.parquet"
  - split: test
    path: "windows/test/*.parquet"
  - split: guard
    path: "windows/guard/*.parquet"
  - split: original_holdout
    path: "windows/original_holdout/*.parquet"
- config_name: sessions
  data_files:
  - split: train
    path: "sessions/train/*.parquet"
  - split: validation
    path: "sessions/validation/*.parquet"
  - split: test
    path: "sessions/test/*.parquet"
- config_name: receivers
  data_files:
  - split: train
    path: "receivers/train/*.parquet"
  - split: validation
    path: "receivers/validation/*.parquet"
  - split: test
    path: "receivers/test/*.parquet"
- config_name: history
  data_files:
  - split: train
    path: "history/train/*.parquet"
  - split: validation
    path: "history/validation/*.parquet"
  - split: test
    path: "history/test/*.parquet"
  - split: guard
    path: "history/guard/*.parquet"
- config_name: auxiliary
  data_files:
  - split: train
    path: "auxiliary/train/*.parquet"
  - split: validation
    path: "auxiliary/validation/*.parquet"
  - split: test
    path: "auxiliary/test/*.parquet"
  - split: original_holdout
    path: "auxiliary/original_holdout/*.parquet"
---

# Off-air CW survey

This local dataset is a December 2026 snapshot for training and evaluating Morse receivers. The maintained references are the [MorseDecode survey](https://github.com/parsimo2010/MorseDecode/tree/e67abaa9aa4c43231393db99e45f7efad8a28f15/benchmarks/cw/review/dec12) through review 17 and [CWformer](https://github.com/parsimo2010/CWformer/tree/35ef4d3/benchmarks). The cutoff was 2026-12-13 at 17:19 UTC. The dataset contains no decoder predictions as accepted survey targets. It has overlapping views and repeated audio across tables. Do not concatenate the tables to estimate independent hours.

## Start with clips

The default configuration includes 224,513 intervals. Of these, 224,222 have accepted text and 291 retain withheld readings. The 131,740 accepted local examples are usable without downloading any provider material. The other 92,482 accepted examples have exact reconstruction metadata. This corpus records 98 distinct original recordings. The three CC0 recordings also have the original downloads. The seeded noise version is separate from the 98. Thirty-one earlier local originals, three noise captures, eighteen HDSDR files, two wider captures, three CC0 recordings and 41 provider sources make up the inventory.

Use only training rows with verified text for supervised training. Never infer silence from missing text. The split names on disk are train, validation, test, guard and original_holdout. The row field `split` uses `valid` for validation. The original_holdout public recordings and the one-minute local guard intervals are outside training. The long 20 m and 40 m inputs from December 6 and 7 UTC use the reserved final quarter and preceding guard. A session keeps its original allocation across alternative channels. Other corpora can have different prior development histories. Use the published benchmark manifests to reproduce CWformer scores. The survey test directory itself is not the 942-character received-only benchmark.

```python
from pathlib import Path
import sys
root = Path("/path/to/dataset")
sys.path.insert(0, str(root / "tools"))
from read_cw import rows, read_wav
examples = rows(root, "clips", "train",
                columns=["clip_id", "sample_rate", "text", "wav_bytes", "pcm_sha256"],
                filters=[("verified", "=", True), ("distributed", "=", True)])
item = next(examples)
audio, rate = read_wav(item)
print(item["clip_id"], item["text"], rate, len(audio))
```

Hugging Face Datasets can stream a partition without loading a remote script. For example, use `load_dataset("parquet", data_files={"train":"clips/train/*.parquet"}, streaming=True, split="train")` from this directory. Inline waveform columns are nullable binary WAVs. The Python reader handles their integer PCM directly. For random access to survey windows use `read_window(root, row)`. Its index points to the offset and byte length of one FLAC frame stream in the specified binary file. Each object can also be read with one HTTP byte range after obtaining the index. Use the relative paths literally.

## Tables and provenance

| Configuration | Rows | Meaning |
|---|---:|---|
| clips | 224,513 | Original benchmark and the 17 sealed survey batches. Text, status, measurements, decision and source geometry. |
| windows | 3,016,241 | Every signal candidate including short, drifting, low-level, rejected and undecided candidates. A window can contain several signals. |
| sessions | 14,251 | Timed receiver cases including 12,365 nonempty references. Character objects and handoffs preserve the source clock. |
| receivers | 3,271 | Full windows and alternative receiver views keyed by corpus, window and view. |
| history | 29,803 | November and December search excerpts, channel renders, earlier reads and superseded proposals. |
| auxiliary | 6,505 | Legacy intervals, pseudo-labels, noise beds, controlled perturbations, switch examples, paired inputs and crop audits. |

* Join `source_id` to `manifests/recordings.json`. It identifies the survey master by SHA-256. This file gives format, sample rate, frequency center where known, original name, partition boundaries in native frames, checksums and ordered parts. Provider masters also identify the upstream file separately. For composite auxiliary inputs use `source_ids`, `parent_ids` and `origin_json`. Synthetic-only examples have no physical transmitter.
* Times in `start_s` and `end_s` are half-open in master seconds. For clips, integer start and end frames are local to the 8 kHz render. For windows, `start_48k` through `end_48k` give the context span on a 48 kHz clock. The core fields mark the discovery interval. Receiver start frames refer to the file indicated by the row and its clock origin. Offset and RF are in Hz. Audio frequency and target pitch describe the audio view. Null means unavailable or inapplicable. Never infer absolute RF from a WebSDR tone alone.
* For survey clips join on `pack` and `window_id`. A window ID is SHA-256 of the ASCII bytes `8000/2/` followed by little-endian signed 16-bit mono PCM. `verified_clips` and `withheld_clips` identify subintervals. Only the indicated spans have references. In sessions join on corpus and window ID. In history use part and trial ID. Uncertain text lives in proposed_text, reader fields or evidence. A blank or missing review is not a negative label. Preserve keyed punctuation, spaces and prosigns before choosing a display normalization.
* The metadata field `distributed` distinguishes stored audio from provider reconstruction. The 1,945,756 local windows are compressed losslessly. The remaining 1,070,485 are linked to provider material. A valid local WAV can still be unverified. Window read attempts and conventional or synthetic targets are hypotheses unless a reviewed interval accepts them. The archive includes 160 historical channels reconstructed without a prior byte digest. Their acquisition fields distinguish those from the archived or hash-matched material.
* The survey used blinded, frozen signal readers and agreement rules plus selected independent adjudication. Accepted means accepted under that procedure. Readers can share timing errors or confuse neighboring stations. The accepted text is not a human-by-human re-transcription. `observations/PACK/*.jsonl.gz` preserves each completed and locked reader pass. Exclude IDs in the corresponding `exclude_controls.json` before joining on blind IDs. `evidence/` retains locks, timing, alternate or older transcripts, eligibility decisions and methods. `manifests/withhold.json` preserves 175 uncertain, 102 disputed, 13 alternate-modulation and one conflicting reading. Separate historical proposals and teacher targets are unsuitable as gold labels.
* The cutoff excludes unsealed work from interrupted supplementary passes. All 15 completed candidate inventories remain available. There is no claim of perfect signal recall or complete transcription. Derived views reuse samples, so different IDs need not be independent. The paired development items are evaluation derivatives, including some with training parents. Strong adjacent interference, ambiguous spaces, crop edges, fading, very fast or slow sending, and uneven keying remain difficult.

## Restore and verify

From this directory run the tools with Python 3.12. The tested environment uses numpy 2.5.5, scipy 1.18.1, soundfile 0.14.0 with libsndfile 1.2.2, pyarrow 26.0.1 and imageio-ffmpeg 0.6.0. For RAR reconstruction install node-unrar-js 2.0.2 in an accessible Node modules directory or provide the path to 7-Zip with `--sevenzip`. Some historical lossy sources emit metadata or bitstream warnings. The checksums determine success.

```sh
python -B tools/verify.py . --metadata
python -B tools/read_cw.py . --split train --out ../example.wav
python -B tools/reconstruct.py . SOURCE_ID ../local
python -B tools/reconstruct.py . EVENT ../restored --input /path/to/provider-download --clips --sessions --auxiliary
python -B tools/reconstruct.py . EVENT ../restored --input /path/to/provider-download --windows --id WINDOW_ID
```

Replace uppercase placeholders with actual values from the manifests. Use a separate output directory. Without options the reconstruction command restores a master. For local originals it joins the numbered parts in order and verifies the complete file. HDSDR headerless I/Q uses the encoding, channel count and frame clock in the source register. A repaired interpretation never replaces the original bytes. For provider material find the exact `upstream.url` in `manifests/recordings.json`. Download it under the provider's terms. Check the upstream SHA-256 or, for an archive, its archive digest and exact member name. Pass the archive, checked member or a populated CWformer checkout. One container needs the included FFmpeg conversion recipe. The script checks decoded samples, master, session and clip hashes. For one excerpt use `--clips --id CLIP_ID`. For every provider survey waveform omit the ID and use `--windows`. Continuous receiver replay retains the historical seek order. The audit script checked all 41 masters and 343 historical views and reconstructed the 107 excluded auxiliary excerpts. Individual survey windows can be independently checked by their IDs. Provider URLs and access policies may change.

`SHA256SUMS` covers every distributed file except itself. `manifests/coverage.json` gives counts per partition. Metadata verification checks membership, table schemas, time bounds, checksums of small evidence, catalog joins and FLAC offsets. Omit `--metadata` to also hash the data files. Use `--decode-all` to decode every stored waveform. The builder compares every compressed window to its pre-compression PCM and hashes each output part.

## Rights and use

This package has mixed provenance. The three public source files are marked CC0-1.0 and are credited in `manifests/downloads.json` and the source registry. The 54 user-collection masters and derived material carry no new blanket redistribution license. The CWformer code license is in `tools/CWformer-LICENSE`. Other code, annotations and recordings retain their applicable terms. The 41 third-party masters and their waveforms are omitted. Their metadata and reconstruction instructions do not grant reuse rights. Review source permissions, privacy and callsigns before any public release. Do not use these recordings to identify operators. This package is staged locally and has not been uploaded. Check the destination's large-dataset quota before transfer.
