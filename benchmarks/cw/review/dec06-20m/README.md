# December 6 source rescan and new 20 m HDSDR recording

This review covers all nine available Gqrx native IQ recordings and the full
`HDSDR_20261206_170425Z_14046kHz_RF.wav` recording from the Xiegu G7250 and attic
EFHW. The Gqrx rescan emphasized unscored low-SNR, slow, uneven, fast, extended,
and overlapping CW. The HDSDR survey searched for readable CW across both sides
of its recorded passband. A frequency interval can contain both sides of a QSO,
and one station can appear in several intervals.

## Released passages

| Measured regime | Gqrx rescan | HDSDR 20 m | Added | Edits / reference characters | Character accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| All clips | 1,003 | 1,174 | 2,177 | 1,631 / 15,446 | 89.44% |
| SNR ≤5 dB in 250 Hz | 55 | 234 | 289 | 655 / 1,703 | 61.54% |
| Character speed ≤15 WPM | 30 | 165 | 195 | 314 / 1,236 | 74.60% |
| Character speed ≤10 WPM | 1 | 18 | 19 | 16 / 65 | 75.38% |
| Character speed >40 WPM | 10 | 2 | 12 | 15 / 76 | 80.26% |
| Character speed >50 WPM | 0 | 0 | 0 | — | — |
| Element jitter >10% | 17 | 81 | 98 | 203 / 581 | 65.06% |
| SNR ≤5 dB and element jitter >10% | 1 | 45 | 46 | 164 / 254 | 35.43% |
| At least 15 seconds long | 5 | 44 | 49 | 126 / 1,415 | 91.10% |
| Verified in-band QRM | 105 | 14 | 119 | 131 / 907 | 85.56% |
| QRM unclassified | 898 | 1,160 | 2,058 | 1,500 / 14,539 | 89.68% |

The acoustic rows overlap. The default streaming decoder from `55b9870`
copied 1,591 new clips exactly. Character accuracy on the entire 7,740-clip
field corpus is 96.15% with 2,179 edits over 56,567 reference characters and
6,900 exact copies. The previous 5,563 field labels and audio are unchanged.
The corpus fingerprint is `01e114bade9b9e54dec63a2ee1009ea2018bd15b7c5e5ef55802fe61f8ada1cc`.
[Per-clip references, predictions, and measurements](scored.csv)

The Gqrx additions contain 42.08 scored minutes and the HDSDR additions
contain 90.91 scored minutes, summed across simultaneous channels. The
fastest verified clip measured 48.0 WPM in Gqrx and 41.4 WPM in HDSDR.
The new material includes a 35.09 s weather report, a 31.60 s conversation
about working at a county hospital, and 28.91 s about a mobile whip antenna.
[Weather report](../../audio/hdsdr-20m-8cb25876afb4-34599464-0.wav) · [County hospital](../../audio/hdsdr-20m-16c5e3c0bae7-9281186-0.wav) · [Mobile whip](../../audio/hdsdr-20m-6705f94bc970-31133420-0.wav)

## Capture coverage

| Input | Originals | Duration | Search windows | Spectral peaks tested | Anonymous trials |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gqrx native IQ | 9 | 51 min 58.16 s | 872 | 145,999 | 447 |
| HDSDR primary survey | 1 | 1 h 13 min 4.34 s | 275 | 12,484 | 1,735 |
| HDSDR retry across the same capture | 1 | 1 h 13 min 4.34 s | 110 | 5,491 | 666 |
| HDSDR independent retunes of selected passages | 1 | Selected intervals | — | — | 45 |

The HDSDR file contains 210,448,384 stereo signed-16-bit IQ frames at 48 kHz.
The auxiliary header gives 14,045,536 Hz and 17:04:25.136 UTC. The elapsed
sample clock defines the scored source bounds. The nominal search span was
14,021.536–14,069.536 kHz. The primary survey uses 4 Hz and 16 Hz spectral
bins with both short and sustained contrast tests. Four-to-twenty-millisecond
coherent filtering analyzes the keying. A second pass uses up to 46 s of
context and stronger rejection of neighbor power and spurious low-level
marks. A near-continuous line around offset −14,888.6 Hz generated plausible
65–75 WPM strings in envelope fits. The source spectrogram shows sustained
power where those fits propose key-up gaps. Those strings were excluded.
[HDSDR capture parameters](hdsdr-coverage.json) · [All RF hypotheses](hdsdr-rf-survey.jsonl.gz)

The Gqrx rescan follows 13 band slices, including the recorded 15 m, 17 m,
20 m, 30 m, and 40 m portions of the two 10 MS/s files. It tested 27,897
time-frequency hypotheses. It masked the old catalog by original SHA-256,
RF frequency, and sample interval. A second check compared coincident
modulation at distant frequencies. One pair of equal-power images was
separated by roughly 2.60 kHz and had correlation 0.85–0.90 in its keyed
envelopes. Only the selected RF copy supplied excerpts. Two passages from
different captures share the wording `MOBILE WHIP`. The HDSDR and Gqrx
copies occur at different frequencies, nominally 14,033.342 kHz and
14,119.860 kHz. Their timing differs even after fitting a uniform speed
ratio of 0.832. Matching edges still have 35 ms RMS timing residual, so
the two passages are identified as similar material in separate captures.
[Gqrx coverage and regime counts](gqrx/coverage.json) · [Gqrx review and replay evidence](gqrx/review-evidence.tar.gz)

## Reference and RF checks

The independent readers received anonymous WAVs and their intended pitches.
Each froze its mark times before comparison. The scored excerpts require
time-aligned dot/dash agreement, letter boundaries, and corroborated word
spacing. In weak or disputed passages a reader inspected the carrier ridge,
off-channel energy, envelope, and phase. Several slow senders use markedly
extended character spacing. The adjudication ledger preserves the measured
gaps that justified joining the characters in `WD6V` and `K6YK`. In
`CONTY`, the key-up interval contains no additional letter. Fades and
conflicting keying remain in the evidence for later review. The candidate
counts include steady lines, digital modulation, and unreliable Morse
hypotheses. A readable CW portion can remain below the sensitivity of
these searches, especially under stronger co-channel keying.
[HDSDR first passes](hdsdr-first-passes.jsonl.gz) · [Independent HDSDR reads](hdsdr-blind-reads.jsonl.gz) · [Manual checks](hdsdr-hand-reads.jsonl.gz) · [Retuned blind reads](hdsdr-retuned-reads.jsonl.gz) · [Trial dispositions](hdsdr-dispositions.jsonl.gz) · [Acoustic adjudications](adjudications.json)

Published clips are 8 ksample/s with nominal tones from 465 to 960 Hz,
filter widths from 145 to 755 Hz, and 1,886 targets off center. The
receiver shapes include several Butterworth orders and Hann, Hamming,
and Blackman FIRs. In
QRM clips the secondary signal survives in the released waveform and is
visible at a distinct frequency in the target's key-down intervals. Some
secondary traces have readable CW and others are steady or drifting lines.
The `KI6M` and `K6YK` cuts illustrate a collision between independently
keyed carriers about 87.5 Hz apart. Each reference identifies the intended
RF channel. The QRM evidence records the observed secondary pitch and its
measured level. All remaining clips have unclassified QRM status.
[KI6M with the stronger rival](../../audio/hdsdr-20m-c16a04dc17c0-29879215-0.wav) · [K6YK reciprocal view](../../audio/hdsdr-20m-cbf00682d1a3-29880821-0.wav) · [QRM observations used to select the receiver passband](qrm-sightings.jsonl) · [Released cuts, mark guides, and receiver recipes](decisions.jsonl.gz)

## Reproduce the audio

Run from the checkout with Python development dependencies installed.
The replay verifies the original capture hashes and regenerates the scored
WAVs, including the intermediate channelizer stage for the 10 MS/s IQ.

```sh
python -m benchmarks.cw.review.dec06-20m.replay recordings
```

Use `--format wav` for the HDSDR source or `--format raw` for the Gqrx
sources. To repeat the HDSDR survey, use `survey` with optional `--start`
and `--stop` at 16 s boundaries. `retry` reads the resulting survey
ledgers. The separate reader implementations are archived alongside the
frozen copies. The original raw recordings are needed for every replay.
[Reader tools](hdsdr-independent-tools.tar.gz) · [Production decoder results for each new WAV](scored.csv)
