# Coherent search for short, drifting signals

The four [broad searches](protocol.md) already admit quite weak and irregular sending. A particularly difficult group in the [receiver trials](extreme-checks.md) was the six-second signal at −14 dB. It is easy to miss the center of such a signal if the frequency drifts through adjacent FFT bins. The optional fifth pass in [find-cw](../../../../.agents/skills/find-cw/) multiplies each four-second interval by a bank of seven quadratic phase corrections. Their slopes span −0.9 to 0.9 Hz/s in 0.3 Hz/s steps. It uses 50% overlap, a Tukey taper and a 0.25 Hz grid. It estimates the local floor in 64 Hz regions, tests a bin plus half its immediate neighbors and uses a normalized power threshold of 16.0. Each new peak is outside the 8.75 Hz exclusion around prior centers. Render a 184 Hz passband for the full padded tile, consistent with the earlier transient survey. No keying or language test is required.

An exploratory comparison of several spectral estimates near 1,008 previously simulated placements motivated the settings. The following results are from a **new** full-band [trial](drift-sensitivity.json) in copies of the original HDSDR training data. Each placement receives the same treatment with and without the injection. Measure the first center within 10 Hz and report the unchanged trial separately.

| Injected case | Four passes | Five passes | Trials |
|---|---:|---:|---:|
| All | 1,397 | 1,414 | 1,512 |
| Unmodified background coincidences | 145 | 166 | 1,512 |
| 6 s at −14 dB | 58 | 63 | 126 |
| 24 s at −14 dB | 109 | 113 | 126 |
| 6 s at −11 dB | 99 | 106 | 126 |
| 24 s at −11 dB | 126 | 126 | 126 |
| −8 dB | 249 | 250 | 252 |
| 3 WPM | 212 | 212 | 216 |
| 96 WPM | 190 | 195 | 216 |
| Erratic sending | 233 | 237 | 252 |
| Hesitations | 215 | 222 | 252 |
| Swing | 236 | 240 | 252 |
| Bug-style weighting | 240 | 241 | 252 |
| Abrupt speed changes | 238 | 239 | 252 |
| Regular sending | 235 | 235 | 252 |

The 17 rescues are all clear on the unmodified audio across all five passes. At the 1,346 positions clear in those controls, 1,248 signals received a review channel. Coincidences can be real nearby stations, digital signals, sidebands or noise. The placements share background recordings. These counts do not support a claim that the survey is complete, or that the admitted carriers transmit readable CW. The independent [reading trials](corroboration.md) measure a different and much more restrictive outcome.

## Reproduction

The following commands run from the MorseDecode root. Use an empty destination. The HDSDR finder manifest supplies the same native frames, offsets and training partitions as the initial inventory.

```sh
python .agents/skills/find-cw/scripts/check_sensitivity.py HDSDR benchmarks/cw/review/dec12/hdsdr-captures.json check.json --stations 24 --seed 283107 --drift-pass --repeats 3
python -m benchmarks.cw.review.dec12.drift hdsdr HDSDR WORK/hdsdr-drift
python -m benchmarks.cw.review.dec12.drift legacy recordings WORK/legacy-drift --cache WORK/legacy
python -m benchmarks.cw.review.dec12.archive_index WORK/hdsdr-drift
```

For the other recordings, replace `legacy` with `wide`, `public`, `noise` or `external` and supply the corresponding directory of originals or registered conversions. For a new recording start with the skill and use `--drift-pass` in a single run. The separate [incremental script](drift.py) binds the prior survey hashes, verifies the original source, time boundaries and all earlier frequency tiles, and delivers only the additional WAVs. Use the blind review skill with the same separation and independent freezes as for the original packs.
