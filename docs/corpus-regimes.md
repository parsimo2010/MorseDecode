# MorseDecode accuracy by field recording characteristics

MorseDecode at `eb96f99` copied **5,236 of 5,465 clips exactly (95.81%)**. Across 40,690 reference characters it made 489 edits, for **98.80% character accuracy**. Ten original November and December RF captures supply 5,223 clips (95.57%). The six holdout clips cover only 54 characters from three sources.

Each released WAV was hash-checked and replayed through a fresh default decoder in 20 ms blocks with automatic speed and pitch. The measurements and QRM observations were joined to the output afterward. Character accuracy is 100 × (1 − total edits / reference characters), counting insertions, deletions and substitutions, including spaces and expanded prosigns. Exact clips have zero edits. Each acoustic row groups by the available measurement of the named characteristic. Upper endpoints belong to the lower bin. A missing measurement gets its own row. Source counts merge channel renders by original capture hash and public-audio variants by their original source URL. One source can contribute to several rows.

[Contingency tables as CSV, including empty cells and raw counts](../benchmarks/cw/regime-accuracy.csv) · [Acoustic measurement definitions](../benchmarks/cw/measurements.md) · [Per-clip QRM observations](../benchmarks/cw/review/qrm-audit.csv)

## Speed, signal strength and timing

Speed means character WPM. SNR estimates keyed signal power relative to the local key-up background in a 250 Hz band. Tight (≤5%), moderate (>5–10%) and loose (>10%) refer to element jitter, the median fractional deviation of marks and intra-character gaps from their respective medians. Longer pauses between letters or words are measured separately.

### Character speed (WPM)

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤15 | 90 | 7 | 679 | 24 | 96.47% | 76 (84.44%) |
| >15–20 | 474 | 26 | 4,517 | 128 | 97.17% | 410 (86.50%) |
| >20–30 | 2,872 | 21 | 19,831 | 200 | 98.99% | 2,781 (96.83%) |
| >30–40 | 1,973 | 12 | 15,102 | 77 | 99.49% | 1,930 (97.82%) |
| >40–50 | 37 | 4 | 288 | 5 | 98.26% | 33 (89.19%) |
| >50 | 3 | 2 | 9 | 1 | 88.89% | 2 (66.67%) |
| Unknown | 16 | 7 | 264 | 54 | 79.55% | 4 (25.00%) |

### SNR (dB in 250 Hz)

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤5 | 21 | 6 | 108 | 6 | 94.44% | 18 (85.71%) |
| >5–10 | 319 | 15 | 1,770 | 69 | 96.10% | 278 (87.15%) |
| >10–15 | 1,355 | 21 | 8,688 | 148 | 98.30% | 1,283 (94.69%) |
| >15–20 | 1,637 | 24 | 12,551 | 93 | 99.26% | 1,586 (96.88%) |
| >20 | 2,115 | 23 | 17,305 | 115 | 99.34% | 2,066 (97.68%) |
| Unknown | 18 | 7 | 268 | 58 | 78.36% | 5 (27.78%) |

### Element jitter (%)

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤2 | 2,735 | 31 | 21,014 | 192 | 99.09% | 2,653 (97.00%) |
| >2–5 | 2,167 | 18 | 15,761 | 125 | 99.21% | 2,094 (96.63%) |
| >5–10 | 465 | 16 | 3,210 | 93 | 97.10% | 415 (89.25%) |
| >10 | 55 | 10 | 349 | 15 | 95.70% | 47 (85.45%) |
| Unknown | 43 | 15 | 356 | 64 | 82.02% | 27 (62.79%) |

### Speed × SNR

Each cell gives **clips / character accuracy**. The slow, medium, fast and very fast rows correspond to ≤20, >20–30, >30–40 and >40 WPM. Low, medium and high SNR correspond to ≤10, >10–20 and >20 dB.

| Character speed | Low SNR | Medium SNR | High SNR | SNR unavailable |
|---|---:|---:|---:|---:|
| Slow | 69 / 94.84% | 347 / 96.63% | 146 / 98.66% | 2 / 0.00% |
| Medium | 185 / 96.51% | 1,626 / 99.20% | 1,061 / 99.00% | 0 / — |
| Fast | 84 / 96.05% | 995 / 99.34% | 894 / 99.85% | 0 / — |
| Very fast | 2 / 100.00% | 24 / 97.38% | 14 / 99.01% | 0 / — |
| Unknown | 0 / — | 0 / — | 0 / — | 16 / 79.55% |

### Speed × element timing × SNR

All three measurements are available for 5,422 clips. The 43 others contain 356 characters and 64 edits (82.02% accuracy). The CSV includes their individual missing-value combinations. An empty cell has no accuracy estimate.

| Character speed | Element timing | Low SNR | Medium SNR | High SNR |
|---|---|---:|---:|---:|
| Slow | Tight | 54 / 94.69% | 285 / 97.20% | 133 / 98.89% |
| Slow | Moderate | 10 / 96.92% | 52 / 94.35% | 10 / 94.12% |
| Slow | Loose | 3 / 87.50% | 9 / 88.61% | 2 / 95.45% |
| Medium | Tight | 133 / 97.12% | 1,466 / 99.37% | 1,027 / 99.12% |
| Medium | Moderate | 38 / 93.68% | 139 / 98.01% | 31 / 94.15% |
| Medium | Loose | 8 / 100.00% | 16 / 98.86% | 2 / 100.00% |
| Fast | Tight | 53 / 97.71% | 880 / 99.36% | 854 / 99.90% |
| Fast | Moderate | 27 / 92.90% | 103 / 99.07% | 37 / 98.81% |
| Fast | Loose | 3 / 93.33% | 9 / 100.00% | 1 / 100.00% |
| Very fast | Tight | 1 / 100.00% | 7 / 93.94% | 9 / 100.00% |
| Very fast | Moderate | 0 / — | 15 / 98.68% | 3 / 100.00% |
| Very fast | Loose | 0 / — | 1 / 66.67% | 1 / 100.00% |

## QRM in field recordings

The catalog explicitly tags five QRM clips. They score 96.43% (3 edits / 84 characters). The 5,460 untagged clips score 98.80% (486 / 40,606). Published reviews identify interference on some untagged clips, including two keyed stations in the `W9OD` recording.

I checked 152 distinct WAVs for a competing transmission or sustained interfering line alongside the target in the default 400–1000 Hz band. I also counted QRM established by a clip tag or published clip-specific review. “None detected” means the released audio showed no identifiable overlap under that inspection. Receiver filters or a coincident interferer can hide a second signal. Broadband noise, fades, and station changes with ambiguous overlap were insufficient on their own to establish QRM. The other 5,313 clips have no QRM determination from this audit.

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| QRM present | 22 | 11 | 252 | 42 | 83.33% | 13 (59.09%) |
| No QRM detected | 106 | 17 | 1,123 | 21 | 98.13% | 93 (87.74%) |
| Indeterminate | 24 | 9 | 327 | 18 | 94.50% | 19 (79.17%) |

The audit drew 24 clips apiece from the earlier recordings, November 29, December 5 and December 6 by ordering clip IDs by the SHA-256 digest of `MorseDecode-QRM-audit-v1/` followed by the ID. It also included ten previously discussed or tagged clips (two already in the sample) and the 12 strongest remaining secondary-tone candidates in each group (48 clips). The secondary-tone screen used an 80 ms Hann window, candidate pitches at least 60 Hz from the measured target, and the 85th percentile over time of the smaller of local spectral contrast and target-relative level plus 20 dB. The numbered spectrograms were reviewed without clip scores. The audit ledger retains the visual observation and the evidence used for final status.

Only two clips in the 96-clip stratified sample had established QRM. Both copied exactly across 46 characters. On the 13 confirmed overlaps from the spectral shortlist, accuracy was 59.38% (26 edits / 64 characters). The sampling method deliberately concentrates conspicuous competing signals, so the combined audit cannot estimate QRM prevalence or its causal cost. The Crowley bulletin illustrates the range of outcomes. The same 49-character sentence copied exactly on both its earlier clear occurrence and its later occurrence with a signal near 690 Hz. [Crowley matched passage](../benchmarks/cw/README.md#w1aw-bulletin-and-nearby-interference) · [Blind review of the two-station and co-channel examples](decoder-benchmarks.md#blind-spot-checks)

### A paired competing-station test

The 85 stratified-sample clips with no detected QRM were each replayed four times. The reference station, background noise, starting position and gain were held fixed within each set of four. The added station repeats a separate Morse exchange 120 Hz away in the decoder passband, at a clip-specific 18–32 WPM and starting position. Its levels are relative to the target’s estimated keyed amplitude from a 25 ms Hann-windowed measurement at the catalog pitch. The decoder receives only mixed audio. Each row scores the same 981 reference characters.

| Added keyed station | Target character edits | Target CER | Exact target clips |
|---|---:|---:|---:|
| None | 14 | 1.43% | 77/85 |
| 6 dB weaker | 15 | 1.53% | 76/85 |
| Equal level | 499 | 50.87% | 47/85 |
| 6 dB stronger | 1,010 | 102.96% | 1/85 |

When the receiver copies a competing transmission, its extra letters count as insertions against the reference station. This can raise CER above 100%. This experiment measures automatic target selection at one separation with a synthesized second station. [Paired replay script](../benchmarks/cw/review/paired_qrm.py)

## Other recording characteristics

Spacing ratios use the measured letter gap divided by three dit units and the word gap divided by seven. A ratio of 1.5 means a gap 50% longer than standard. The combined ratio weights letter and word gaps as in PARIS and requires three letter gaps and two word gaps. Mark level span is the 90th minus 10th percentile of mark power in dB. Fading, interference and level changes can all contribute.

### Letter spacing / standard

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤0.8 | 12 | 5 | 65 | 0 | 100.00% | 12 (100.00%) |
| >0.8–1.2 | 4,765 | 32 | 36,607 | 254 | 99.31% | 4,642 (97.42%) |
| >1.2–1.5 | 279 | 19 | 2,100 | 99 | 95.29% | 224 (80.29%) |
| >1.5 | 19 | 10 | 153 | 21 | 86.27% | 6 (31.58%) |
| Unknown | 390 | 22 | 1,765 | 115 | 93.48% | 352 (90.26%) |

### Word spacing / standard

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤0.8 | 12 | 6 | 340 | 35 | 89.71% | 3 (25.00%) |
| >0.8–1.2 | 1,118 | 25 | 15,271 | 107 | 99.30% | 1,069 (95.62%) |
| >1.2–1.5 | 112 | 16 | 1,384 | 23 | 98.34% | 100 (89.29%) |
| >1.5 | 85 | 8 | 1,033 | 25 | 97.58% | 71 (83.53%) |
| Unknown | 4,138 | 29 | 22,662 | 299 | 98.68% | 3,993 (96.50%) |

### Combined spacing / standard

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤1.2 | 1,112 | 25 | 15,844 | 119 | 99.25% | 1,063 (95.59%) |
| >1.2–1.5 | 67 | 12 | 1,026 | 33 | 96.78% | 50 (74.63%) |
| >1.5 | 23 | 4 | 255 | 14 | 94.51% | 16 (69.57%) |
| Unknown | 4,263 | 29 | 23,565 | 323 | 98.63% | 4,107 (96.34%) |

### Mark level span, dB

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤3 | 2,854 | 32 | 21,438 | 212 | 99.01% | 2,751 (96.39%) |
| >3–6 | 1,977 | 19 | 14,247 | 146 | 98.98% | 1,904 (96.31%) |
| >6–10 | 479 | 16 | 4,059 | 51 | 98.74% | 448 (93.53%) |
| >10 | 33 | 5 | 381 | 4 | 98.95% | 31 (93.94%) |
| Unknown | 122 | 18 | 565 | 76 | 86.55% | 102 (83.61%) |

### Dah / dit mark duration

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤2.7 | 89 | 13 | 800 | 38 | 95.25% | 72 (80.90%) |
| >2.7–3.3 | 4,654 | 31 | 34,940 | 325 | 99.07% | 4,489 (96.45%) |
| >3.3 | 660 | 16 | 4,522 | 67 | 98.52% | 627 (95.00%) |
| Unknown | 62 | 16 | 428 | 59 | 86.21% | 48 (77.42%) |

### Target audio pitch, Hz

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| ≤500 | 847 | 10 | 5,888 | 28 | 99.52% | 829 (97.87%) |
| >500–650 | 1,722 | 12 | 12,607 | 144 | 98.86% | 1,660 (96.40%) |
| >650–800 | 1,641 | 30 | 13,115 | 204 | 98.44% | 1,535 (93.54%) |
| >800–900 | 1,038 | 10 | 7,196 | 38 | 99.47% | 1,016 (97.88%) |
| >900 | 201 | 2 | 1,620 | 21 | 98.70% | 192 (95.52%) |
| Unknown | 16 | 7 | 264 | 54 | 79.55% | 4 (25.00%) |

### Operating activity

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| bulletin | 34 | 2 | 877 | 77 | 91.22% | 12 (35.29%) |
| club-calling | 2 | 1 | 30 | 4 | 86.67% | 1 (50.00%) |
| contest | 2,442 | 13 | 20,402 | 62 | 99.70% | 2,405 (98.48%) |
| general-calling | 218 | 10 | 1,811 | 13 | 99.28% | 213 (97.71%) |
| pota | 74 | 6 | 562 | 45 | 91.99% | 55 (74.32%) |
| practice | 4 | 2 | 22 | 15 | 31.82% | 2 (50.00%) |
| ragchew | 511 | 12 | 5,703 | 114 | 98.00% | 453 (88.65%) |
| unknown | 2,180 | 18 | 11,283 | 159 | 98.59% | 2,095 (96.10%) |

### Reference length in words

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 2,195 | 23 | 9,080 | 156 | 98.28% | 2,126 (96.86%) |
| 2 | 1,911 | 23 | 13,029 | 88 | 99.32% | 1,852 (96.91%) |
| 3–4 | 1,215 | 22 | 13,882 | 113 | 99.19% | 1,158 (95.31%) |
| 5+ | 144 | 22 | 4,699 | 132 | 97.19% | 100 (69.44%) |

### Recording split

| Regime | Clips | Sources | Ref. chars | Edits | Char. accuracy | Exact clips |
|---|---:|---:|---:|---:|---:|---:|
| development | 5,459 | 31 | 40,636 | 474 | 98.83% | 5,232 (95.84%) |
| holdout | 6 | 3 | 54 | 15 | 72.22% | 4 (66.67%) |

The CSV also includes letter- and word-gap jitter, effective WPM, source activity context, annotated sending style, timing-alignment method and individual reception tags. Reception tags can overlap. Only seven clips carry an explicit sending-style label.

## Priorities for new recordings

1. **Paired interference samples.** Record the same target station before and during a second station or steady carrier. Retain native IQ when available. Mark the intended station, both pitches, their relative levels, overlap time, and whether a reviewer found QRM present, absent or uncertain on the released clip. A first batch of 50 present/clear pairs across several sessions would address the difference between the weak-neighbor and equal-level results.
2. **Long passages with unusual spacing.** Only 19 clips have letter gaps over 1.5× standard. Six copy exactly (86.27% character accuracy). Only 12 have word gaps at or below 0.8× standard, and three copy exactly. Collect multi-sentence hand-sent QSOs, intentional Farnsworth sending and bulletins with at least several word breaks. Log the key type where known. There are 34 bulletin clips from only two sources, of which 12 copied exactly.
3. **The weak and irregular combinations.** Only 21 clips measure ≤5 dB SNR, including two at or below 0 dB. Only 14 combine ≤10 dB with >10% element jitter, and only one combines ≤5 dB with >10% jitter. Get readable weak signals with tight timing and with irregular timing from several senders, including slow operators. Preserve well-labeled clips whose timing alignments fail. The 16 unresolved clips account for 54 edits.
4. **Speed extremes and fresh holdout sessions.** Only three clips exceed 50 WPM, totaling nine reference characters. There are 90 at ≤15 WPM. Collect complete exchanges at both extremes, especially weak very-fast signals (two clips above 40 WPM at ≤10 dB). Reserve whole new capture sessions, operators and receivers for holdout before tuning. Repeated calls from a single contest capture contribute relatively little independent coverage.

## Reproduction

Run the following from the checkout containing this report. The measured decoder and catalog are from revision `eb96f99`. Join each score to its catalog measurements by clip ID and pool edit and character counts within each regime. The paired test reads the audit ledger shipped with the report.

```sh
python tests/recordings.py --utah --predictions predictions.jsonl
python benchmarks/cw/benchmark.py score predictions.jsonl --json
python -m benchmarks.cw.review.paired_qrm
```

Scored catalog SHA-256: `e7d6078ef5c052300b85288e7a374e77fd743e9ca300065c3cd4ae48b4bf0eb9`.
