# December 2026 off-air survey

[Recording-by-recording results](all-recording-summary.csv) · [Local recording results](recording-summary.csv) · [Collection and clocks](protocol.md) · [Download the benchmark](https://github.com/parsimo2010/MorseDecode/releases/tag/cw-survey-20261212) · [Portable dataset format](../../dataset/dataset-card.md)

This snapshot stops at [review 17](spot17/audit.json). The accepted corpus is frozen at e67abaa. The 98 recordings span 177,055 seconds. The survey contributes 216,482 accepted excerpts with 1,100,765 keyed symbols, or 1,290,869 display characters. Adding the original 7,740 references gives 224,222 accepted passages. Repeated carriers and parallel stations can overlap in time.

| Source group | Original recordings | Candidates | Accepted additions | At most 5 dB | At most 10 WPM | Above 40 WPM | Above 10% jitter |
|---|---:|---:|---:|---:|---:|---:|---:|
| New HDSDR | 13 | 535,656 | 79,552 | 18,583 | 305 | 3,122 | 1,443 |
| Previously unused HDSDR pre-run | 1 | 512 | 107 | 6 | 4 | 8 | 0 |
| Earlier partial HDSDR | 4 | 88,818 | 15,370 | 3,653 | 225 | 320 | 293 |
| Legacy | 31 | 252,162 | 22,391 | 6,615 | 62 | 340 | 220 |
| Wider captures | 2 | 1,059,459 | 6,564 | 2,072 | 0 | 146 | 49 |
| Public originals | 3 | 5,867 | 16 | 0 | 0 | 0 | 0 |
| Noise recordings | 3 | 3,282 | 0 | 0 | 0 | 0 | 0 |
| Provider sources | 41 | 1,070,485 | 92,482 | 4,535 | 123 | 8,079 | 558 |
| Total | 98 | 3,016,241 | 216,482 | 35,464 | 719 | 12,015 | 2,563 |

The new recordings run from December 7 at 21:53 UTC through December 12 at 18:50 UTC and total 18 hours, 32 seconds. See the [18-file inventory](captures.json) for exact filenames, signed I/Q format, splits, checksums and source boundaries. Two zero-length WAV headers concealed complete sample payloads. The original bytes are preserved. The [per-file table](all-recording-summary.csv) identifies the 13 additions as `new` and the short previously unused recording separately. Files in inaccessible directories, other encodings and archives were outside byte-level duplicate checking.

## How to interpret the labels

The [find-cw skill](../../../../.agents/skills/find-cw/SKILL.md) finds possible carriers before [blind transcription](../../../../.agents/skills/review-cw/SKILL.md). It searches at several time scales with short-burst and drift passes. In the [drift sensitivity study](drift.md) the five searches provided a view for 1,414 of 1,512 injected examples. There were also 166 matches without an injection. At locations clear in the controls the searches detected 1,248 of 1,346 injections. Neither injection recovery nor the observed distribution of accepted signals establishes recall for all off-air CW. Short weak tones and uneven timing can still be missed. The [extreme speed checks](extreme-checks.md) and [timing results](timing-results.md) document the limitations.

**Independence from the evaluated decoders.** For the December survey additions, signal searches used the recordings directly. Neither MorseDecode nor CWformer predictions seeded candidate discovery or the blind transcriptions. This claim concerns the new readings. It does not establish uniform detection across signal conditions or certify the provenance of every inherited label.

Readers first work from anonymous waveform identifiers without production decoder output or station metadata. Frozen signal readers, agreement and interval checks supply most of the references. The 17 direct audit batches contain 1,152 decisions on 1,117 distinct clips. They are selected samples. They are not an error-rate estimate for all clips. Never treat a rejected or undecoded window as a labeled negative. The stored proposals retain 291 exclusions. The accepted indices apply the [full](spot17/withhold.json) or [local](spot17/local-only.json) ledger. Unfinished supplementary reader runs were stopped and have no role in this snapshot.

SNR uses the 250 Hz measurement. The difficult groups overlap. Only clips with a usable measurement contribute to each threshold. There are 4,436 additions at or below 0 dB, 3,293 above 50 WPM and 590 in the weak and irregular intersection. Most of the fast examples from the 13 new files come from one December 10 recording. Keep all views from the same source interval on the same side of a data split.

## Use the release

From the repository root run `python benchmarks/cw/fetch_audio.py` to install and verify the local receiver excerpts from the release. Existing matching WAV files are reused. The existing 7,740 WAVs are part of the checkout. After installation `python benchmarks/cw/fetch_audio.py --offline --verify-only` checks the extension WAVs. Use [expanded.json](../../expanded.json) for the local benchmark with 131,740 accepted clips. The larger [expanded-sources.json](../../expanded-sources.json) adds 92,482 externally sourced references.

Each database archive includes corpus.sqlite3, inputs.jsonl and verified.json. The inputs list names each clip and its WAV relative to benchmarks/cw. Query the clips and clip_measurements tables by clip ID. Join clips.recording_id to recordings.id and use channel_json for the parent time, tuning and split. Original catalog entries can lack a survey channel. Use the original source registry and catalog in that case. Read the [asset inventory](release-assets.json) to verify release archive sizes and hashes. Audio packs can include withheld examples to preserve the sealed catalogs. Use the accepted SQLite rows or multipart catalog loader for scoring.

The provider database contains text and metadata only for the externally hosted captures. Its source audio is excluded from GitHub. Acquire permitted originals using the [upstream manifests and reconstruction tools](../../dataset/README.md) or the registered [CWformer preparation](https://github.com/parsimo2010/CWformer/blob/35ef4d3/benchmarks/field5/archives.py). With exact survey masters in ORIGINALS, run `python -m benchmarks.cw.review.dec12.restore external ORIGINALS --cache LOCAL_CACHE` to recreate the provider excerpts and check their PCM. The local database needs none of those downloads. Provider rights remain with each original source.
