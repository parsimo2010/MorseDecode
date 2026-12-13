# CW recordings, timed references and local audio generation

This is the compact edition of the [December off-air survey](https://github.com/parsimo2010/MorseDecode/tree/cw-survey-20261212/benchmarks/cw/review/dec12). It contains **@sources@ source recordings**, **@verified@ accepted excerpts**, @held@ withheld readings and recipes for **@windows@ receiver windows**. Every distributed excerpt has a source, clock, split and license identifier. The recording owner authorized the local collection. Other material carries CC0 or CC BY 4.0 with attribution in [LICENSE.md](LICENSE.md). No Google Drive recordings or their derivatives are included.

## Choose your download

| Goal | Files | Size |
|---|---|---:|
| Read the transcripts, marks and gaps or select cases with SQL | `annotations.sqlite` | @dbsize@ |
| Train immediately from checked 8 kHz mono WAVs | `clips/train/*.parquet` | @trainsize@ |
| Use all benchmark splits including held-out data | `clips/**/*.parquet` | @clipsize@ |
| Find interesting intervals, including undecoded signals | `windows/**/*.parquet` | @windowsize@ |
| Work directly from the raw receivers | Selected files in `originals/` listed in `manifests/recordings.json` | @rawsize@ in total |

The training download stands alone. There is no need to render millions of windows or download the raw sources for ordinary supervised training. The complete database also contains held-out text. Keep it out of blind transcription and test-time inputs.

## Train from the default configuration

The Parquet files work with Hugging Face Datasets or PyArrow. Run from the downloaded directory. To stream from a Hub mirror use its repository ID and the `clips` configuration in place of the local Parquet glob.

```python
from datasets import load_dataset
import io, wave
import numpy as np

ds = load_dataset("parquet", data_files={"train": "clips/train/*.parquet"},
                  split="train", streaming=True)
row = next(r for r in ds if r["verified"] and r["text"])
with wave.open(io.BytesIO(row["wav_bytes"])) as wav:
    assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (8000, 1, 2)
    x = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2") / 32768.0
print(row["recording"], row["start_s"], row["rf_hz"], row["text"], len(x))
```

## Explore without downloading audio

`annotations.sqlite` has a `recordings` table, one `clips` row per benchmark excerpt, a `training` view restricted to verified train clips and @marks@ measured key-down intervals in `marks`. A mark belongs to one keyed symbol. A procedural sign can display multiple characters. Both indices start at zero. Time offsets in the marks table are microseconds relative to clip start. The first gap is null. A gap within one symbol separates elements. A change in symbol index denotes a character boundary. Use the literal transcript for spaces.

```sql
SELECT clip_id, recording, start_s, end_s, rf_hz, af_hz, text, character_wpm,
       snr_250hz_db, dit_mark_ms, dah_mark_ms, element_gap_ms, letter_gap_ms,
       word_gap_ms, element_jitter_pct, license_id, parquet_path, row_number
FROM training WHERE snr_250hz_db <= 5 ORDER BY snr_250hz_db LIMIT 10;

SELECT c.clip_id, m.symbol_index, m.mark_index, m.kind,
       c.start_s + m.start_us / 1000000.0 AS mark_start_s,
       (m.end_us - m.start_us) / 1000.0 AS mark_ms, m.gap_before_us / 1000.0 AS gap_ms
FROM clips AS c JOIN marks AS m ON c.id = m.clip
WHERE c.clip_id = '@example@' ORDER BY m.symbol_index, m.mark_index;
```

To retrieve a selected WAV, download its `parquet_path` and select the zero-based `row_number`. The helper `tools/index_clips.py` includes `clip_bytes(root, db_row)` for a pathlib root and sqlite3.Row. You can rebuild the database from the full clips table and manifest with `python -B tools/index_clips.py . ../index.sqlite`.

## Regenerate audio

Use Python 3.12 and the pinned versions in `requirements.txt`. No network, decoder, training checkpoint or search pass is needed. A small self-test uses only the tools, manifest files and the recordings in `manifests/examples.json`. The [sample list](SAMPLES.md) links their exact parts. Each example has a full receiver window and a matching labelled crop. Their hash checks cover the original, regenerated 8 kHz PCM and cropped clip. The benchmark WAV for the same ID is available in the clips table.

```sh
python -m pip install -r requirements.txt
python -B tools/rebuild.py . ../check --samples
python -B tools/rebuild.py . ../audio --clip @example@
python -B tools/rebuild.py . ../audio --source "@recording@" --window @window@
python -B tools/rebuild.py . ../audio --source "@recording@" --master
```

For a clip ID, download the corresponding clips shard and its source's window recipes plus original parts. Earlier benchmark rows with no window ID use their stored, checksum-verified WAV. To regenerate all candidates for one recording, omit `--window` from the third reconstruction command. To reproduce all retained windows use `--all` in place of `--source NAME`. **This can produce @wavsize@ of PCM** plus filesystem overhead. Use `--verify-only` to discard output after checking or `--split train` to select a partition. The command writes outside the dataset. Existing output is checked. Wideband input may need one entire joined recording and its channelized slices as temporary disk space. Add `--keep-cache` to reuse them. Use `--samples --wide` to test the larger KC2LRC example too.

The generator joins source parts in byte order and checks SHA-256. It uses the saved frequency slice, frame bounds, bin, FFT duration, filter and original scaling rule. Window IDs are SHA-256 of the ASCII prefix `8000/2/` followed by signed little-endian mono int16 PCM. Clip hashes cover PCM without the prefix. Tiny floating-point differences across FFT builds can cause hash mismatches. The tool reports mismatches instead of silently accepting different audio.

## Clocks, labels and splits

@split_table@

* `source_id` is the SHA-256 of the survey master. Join `clips` to `windows` on `pack`, `window_id` and `source_id`. An original benchmark clip can have no parent window. Each recipe lists verified and withheld clip IDs separately. The generator uses the master listed in the registry. The four original CC0 downloads and an extra seeded noise variant are also preserved. The variant is identified by its render, with its parent recording as source.
* `start_s` and `end_s` use the master clock and half-open intervals. Window bounds and cores are measured on the 48 kHz receiver grid. Clip frame numbers are offsets in the 8 kHz render. `rf_hz` is the absolute radio frequency where known, `offset_hz` the receiver offset, `af_hz` the audio frequency and `tone_hz` the measured pitch of the clip. A null value means unavailable or inapplicable. Avoid inferring RF from an audio pitch alone.
* The clip table includes symbol and gap durations, speed, element jitter and SNR in a 250 Hz bandwidth. `measurements_json` retains raw counts and measurement methods. `guide_json` gives symbol groups of start, end and Morse element in clip-relative seconds where available. @guides@ clips have guides. Earlier material often has aggregate measurements only. The `sessions` table adds @sessions@ timed receiver cases with character and handoff metadata. Add `clock_origin_s` to receiver-local character times. These overlapping metadata rows are for analysis, with separate receiver audio omitted.
* `verified` denotes an accepted reference. Uncertain, disputed, conflicting and alternate-modulation proposals have null training text. The window statuses distinguish reviewed spans, withheld spans, tentative readings and untranscribed cases. Absence of a label is not evidence of silence. The survey used signal detection and blind readings independent of MorseDecode and CWformer predictions. Agreement checks supplied most labels. Earlier benchmark provenance varies. No claim of complete human review or exhaustive detection is made.
* Use only verified train rows for supervised learning. Within rows, `valid` denotes the validation directory. The two long shared captures have a one-minute guard before the reserved validation tail. Follow `partition` in the registry. Guard and original_holdout are outside training. Multiple channels can share time ranges. Keep related source intervals together and avoid summing durations across tables. The test directory is distinct from prior CWformer evaluation protocols.
* The release omits redundant historical renders, bulk candidate audio and speculative reader logs. It excludes sources without documented redistribution permission, including all Google Drive material, and omits their dependent rows. The [license and source register](LICENSE.md) identifies the applicable terms. See `manifests/coverage.json` for counts. File checksums are in `SHA256SUMS`. Run `python -B tools/verify_compact.py .` for the catalog checks or add `--full` to hash every file in a complete download.
