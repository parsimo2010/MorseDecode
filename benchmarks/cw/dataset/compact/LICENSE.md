# Source permissions and attribution

Use `license_id` on a clip, a window recipe or a session to look up the terms below. Match `source_id` to `manifests/recordings.json` for the recording, credit and original clock. A clip retains its source attribution when extracted or regenerated. There is no single Creative Commons license for this collection.

## owner-authorized

The contributor, parsimo2010, authorized inclusion and redistribution of their own 21 HDSDR, 20 Gqrx, 10 WebSDR and three noise recordings and the corresponding clips for this CW decoder dataset on December 13, 2026. The intended use is training and evaluating CW receivers. This entry records direct permission. The contributor did not designate a standardized public license or make a public-domain dedication. Contact the contributor for rights beyond that permission. WebSDR refers to the contributor's own captures.

## CC0-1.0

The following sources are marked [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Their exact media URLs and checksums appear in `manifests/downloads.json`. The recordings used for the survey are stored separately from the compressed or video originals. Preparation includes decoding, channel selection or mixing, resampling, filtering and the stated shifts. The original survey clocks refer to the resulting WAVs.

| Survey input | Credit and source | Preparation |
|---|---|---|
| freesound-347147-paddle.wav | Mediaman57, [SOS-MorseCode.wav](https://freesound.org/people/Mediaman57/sounds/347147/) | Mono 8 kHz, shifted −1,400 Hz |
| freesound-165450-offair.wav | ok1has, [S57LC/OK1HAS](https://freesound.org/people/ok1has/sounds/165450/) | Mono 8 kHz, shifted +250 Hz. A separately identified derivative adds seeded noise. |
| dod-23735-audio.wav | US Department of Defense, [Technique of Hand Sending](https://archive.org/details/gov.dod.dimoc.23735), 1944, [license metadata](https://archive.org/metadata/gov.dod.dimoc.23735) | Film audio converted to 8 kHz mono |
| forty.wav | Buss1000, [Lots of Morse Code](https://freesound.org/people/Buss1000/sounds/204968/), Quincy, Illinois, 2013 | Decoded stereo at 44.1 kHz |

## CC-BY-4.0

Sam Rose, [KC2LRC (FN13wa) 20M CW Wideband I/Q Recording](https://zenodo.org/records/858422), 2017, [doi:10.5281/zenodo.858422](https://doi.org/10.5281/zenodo.858422). The [repository metadata](https://zenodo.org/api/records/858422) specifies [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). The original 17:00 UTC file is distributed here under the name `kc2lrc-20170821.wav`. Its samples are unchanged. The receiver clips and timing data result from channel selection, filtering, frequency translation, level adjustment, conversion to 8 kHz mono and cropping. Retain the credit, source, license link and indication of changes when sharing these materials.

## Scope

These entries describe the source recordings. The package does not relicense third-party material or grant rights to unrelated projects. No rights are claimed over station identities. Consult the upstream attribution for each source. See the [MorseDecode project](https://github.com/parsimo2010/MorseDecode) for annotation and tool provenance. The included CWformer license covers CWformer material only.
