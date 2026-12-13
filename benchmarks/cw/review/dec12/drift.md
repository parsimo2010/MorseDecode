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

## Local recording coverage

The incremental [search map](hdsdr-drift-survey.jsonl.gz) adds **69,096** distinct channels across all 2,363 HDSDR time tiles, including the earlier partially searched files. The [recipe](hdsdr-drift-recipe.json) binds the original four passes and the [coverage file](hdsdr-drift-coverage.json) includes the full PCM verification. The fifth pass brings HDSDR to 624,986 candidate windows. Frequencies and guards follow the original recording clock. A separate [timed reference check](https://github.com/parsimo2010/CWformer/tree/master/benchmarks/field5) found that the three of 22,032 previously witnessed character intervals still outside a 10 Hz match now have complete coverage at that tolerance. This check tests frequency and time coverage only.

## Full direct recheck of the first four drift packs

| Survey | Added channels | Paired supported keys | New clips after overlap check | Retained after direct review |
| --- | ---: | ---: | ---: | ---: |
| HDSDR | 69,096 | 517 | 58 | 47 |
| Other receiver captures | 29,620 | 113 | 10 | 8 |
| Earlier public samples | 73 | 0 | 0 | 0 |
| Receiver noise donors | 286 | 0 | 0 | 0 |

Every newly selected drift clip from these 55 original files received two additional fresh-context direct reads. All 68 final WAVs were anonymized, and each ledger was frozen before opening the proposed labels. M and N independently measured carrier energy, changes in phase, mark widths and spacing on [the 58 HDSDR clips](spot4/audit.json). They confirmed the literal text on 47, including the one reserved development example, gave the same text with uncertainty on 10 and disagreed on one. A marginal pulse could turn two symbols into a procedural sign. Q and R independently checked [the 10 older clips](spot5/audit.json). Both supported eight. They differed about one initial dot and one word gap. All 13 disputed or uncertain clips are excluded, yielding [75 cumulative exclusions](spot5/withhold.json). No symbol was replaced by a likely word or callsign.

Use [direct_review.py](direct_review.py) to reproduce the final rechecks. From the repository root run the commands below with the original unfiltered part directories. The first step in preparing a new sample is to supply a fresh output folder with `--out` and omit `--after`. Give each independent reader only the anonymous WAVs. Then seal both ledgers before adjudication.

```sh
python -m benchmarks.cw.review.dec12.direct_review hdsdr-sweeps WORK/hdsdr-sweeps-clips spot4 --after spot3
python -m benchmarks.cw.review.dec12.direct_review historical-sweeps WORK/historical-sweeps-clips spot5 --after spot4
```
