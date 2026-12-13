# Compact CW training data

The upload directory is separate from the research archive. This directory contains the exporter, the [dataset card template](CARD.md), [terms and attribution](LICENSE.md) and the standalone tools. No model output or new reviews enter this export.

The frozen build contains 59 recordings, 135,441 accepted clips, 229 withheld proposals and 1,995,369 recipes. The training-only Parquet files occupy 5.37 GB. The full compact distribution occupies 80.21 GB. Its SHA256SUMS digest is `8ffe4b48350e0ed9f80db18c772372b0bc8a15137ab19f1e5531700574ec91ab`. Loading the clips, windows and sessions configurations and regenerating the four sample windows and clips were checked locally.

## Using a download

Start with the release README in the dataset. The recording and clip indexes, license register and reconstruction commands are usable without either decoder. All tools operate locally. The SQLite database is generated from the Parquet metadata, and the window recipes contain their own expected PCM hashes. The 39 excluded third-party sources, including the 24 Google Drive recordings, have no rows or waveforms in this distribution. The maintainer's exclusion CSV is outside the upload directory.

## Maintaining the distribution

Run from the MorseDecode root with Python 3.12 and the [pinned versions](requirements.txt). This builder uses the sealed December working export including its SHA256SUMS, original parts, clips, windows, session metadata, source registry and tool snapshots. It never reads the large window audio or FLAC indexes. The separate acquisition workspace supplies the two licensed survey masters under external-pcm. CWformer supplies the original Quincy download. The corresponding accepted and withheld WAVs must be installed in benchmarks/cw/audio. Source hashes and the initial inventory are pinned to this survey. Keep the destination new and on the same volume as the working export for hard links to the original parts.

```sh
python -B benchmarks/cw/dataset/compact/build.py FULL DEST CWFORMER MATERIAL
python -B benchmarks/cw/dataset/compact/index_clips.py DEST DEST/annotations.sqlite
python -B benchmarks/cw/dataset/compact/rebuild.py DEST SAMPLES --samples --wide
python -B benchmarks/cw/dataset/compact/seal.py DEST SAMPLES
python -B DEST/tools/verify_compact.py DEST
```

Use a new scratch directory for SAMPLES. Ship only DEST. The source downloads and original parts are immutable. The verifier checks the source, permission, split and row inventories. Add `--full` for a fresh whole-file hash pass. Independent fresh licenses or new releases require revisiting the source list and frozen counts.
