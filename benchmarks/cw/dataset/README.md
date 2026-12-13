# Packaging the frozen CW corpus

Use the [compact distribution](compact/README.md) for sharing. It retains the authorized raw captures, benchmark WAVs and timed references. The receiver windows can be regenerated locally. The larger working archive described below includes research material outside the distribution.

[Dataset card](dataset-card.md) · [Standalone reader](read_cw.py) · [Reconstruction tool](reconstruct.py)

The build uses the 17 accepted batches in the December survey at e67abaa. It retains the pre-exclusion clips for provenance, stores withheld text only as a proposal, and links all 3,016,241 candidate waveforms. Unfinished supplementary readers do not contribute to this release. No additional search or decoding is required to consume the export.

## Inputs for the maintainer

The source builder uses the original acquisition workspace. It needs the two repositories with their reviewed audio, the CWformer replay directories, local receiver captures, existing survey work directories with their sealed SQLite indices and anonymous audio, archived channel exports, original public downloads, completed reader ledgers and the November reference snapshot. A Git checkout alone does not include these large files. The packaged data uses relative paths and the standalone tools. It does not depend on a checkout for normal use.

With Python 3.12 and the versions on the card, run these scripts from MorseDecode. Each script accepts `--help`. Use separate empty output and scratch directories. Do not upload scratch directories, the private acquisition paths or provider audio.

1. Run `pack_sources.py CWFORMER OTHER OUT CACHE`, then `clips.py OUT CACHE` and `sessions.py CWFORMER OUT`. Originals larger than one GiB are split without changing bytes. The source registry includes exact URLs and checksums for provider material.
2. Use `pack_windows.py WORK OTHER OUT CACHE` on the 13 local survey packs. Its resumable receipts bind every file to the sorted, control-free candidate IDs. Use `windows.py WORK OTHER OUT WITHHOLD PARTS... --attempts` with the spot17 withhold ledger and the names from expanded-sources.json in order, excluding the original part. This also exports the two provider survey inventories.
3. Use `rebuild_views.py` for the old renders not preserved on disk, and `history.py` for the six historical groups. The November waveforms matched on Linux with Python 3.14.4, NumPy 2.3.5 and SciPy 1.16.3. Preserve the input environment when checking byte-level digests. Use `auxiliary.py CWFORMER OUT` for older intervals and controlled examples. Add the paired and boundary records with `--work WORK` as a separate pass. Preserve both manifests and their distinct parquet parts.
4. Check the original provider downloads with `external_audit.py CWFORMER OUT CACHE`. Run `evidence.py CWFORMER OTHER OUT` with the archived corpus path if moved. It copies review ledgers, the independently locked test and development evidence, the reader and reconstruction tools, card and LFS attributes.
5. Run `finish.py OUT CACHE` to check table counts, origins, intervals, withheld labels and index offsets against the construction receipts and write the file inventory. Use `python -B OUT/tools/verify.py OUT --metadata` for a downloaded copy, or drop the flag for full checksums. All per-part hashes for the local window store were computed on readback. The package does not claim an additional full-machine download test.

The dataset is staged separately from the two Git repositories. Publication is a separate decision subject to source rights and hosting quota. No automated upload is included.
