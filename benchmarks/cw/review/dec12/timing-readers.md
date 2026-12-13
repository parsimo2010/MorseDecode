# Two independent readers for changing timing

O uses phase continuity and several mark thresholds followed by a dynamic program with changing local speed. P uses a separate FIR analysis and two small networks trained on synthetic pulse evidence. P explores timing families with long tails. The two implementations were written and frozen in separate contexts with access to anonymous PCM. Neither uses a decoder under test or a dictionary. The [source and calibration manifest](readers-op.json) binds the source packages and original challenge outputs. Each freshly built reader reproduced its own blind output byte for byte on all 2,718 WAVs.

The [timing review](timing_review.py) can only keep matching literal readings at matching times, abstain, or break a passage. It looks at the shared waveform, mark evidence, variations of the clock, and local weight and spacing distributions excluding the current key. The first 1,359 simulations starting at 898351 provided 13,163 aligned symbol observations and 10,946 adjacent pairs for fitting two vetoes. A pair requires both timed characters and their space decision to be correct. No off-air target contributed to fitting either veto. These models are for review only and do not run in CWformer.

## First control experiment

The [check](timing-check.json) covers 1,359 other realizations starting at seed 899710. They contain 69,357 keyed characters and 225 negative windows. A timed verification requires matching the reference symbol and the pulse intervals. A wrong gap counts a space decision between otherwise verified characters.

| Stage | Verified / accepted | Wrong gaps / checked | Negative windows triggered | Verified / accepted at ≤1 dB |
| --- | ---: | ---: | ---: | ---: |
| O credible | 17,219 / 18,727 | 436 / 14,145 | 0 | 679 / 830 |
| P credible | 20,098 / 21,244 | 514 / 16,153 | 30 | 1,450 / 1,718 |
| Shared proposals | 13,053 / 13,248 | 172 / 11,084 | 0 | 203 / 216 |
| First veto | 6,397 / 6,401 | 3 / 5,656 | 0 | 12 / 12 |

The initial cutoffs of 0.992 per character and 0.990 per pair plus physical checks lost most readable weak and irregular proposals. For example, 724 verified characters under hesitation and 410 under erratic timing fell to zero. Retention was only 72 verified characters for bug keying and 85 for swing. Speed alone was less limiting. The veto retained 36 of 36 accepted at 5 WPM, 1,331 of 1,332 at 68 and 1,145 of 1,147 at 80. These are conditional precision counts. They do not measure the fraction of off-air transmissions found.

Keep this first experiment for comparison when testing larger calibration sets. Any changed cutoff or evidence rule needs an untouched control set and a separate version before field use. Keep the raw independent readings, including disagreements and abstentions.
