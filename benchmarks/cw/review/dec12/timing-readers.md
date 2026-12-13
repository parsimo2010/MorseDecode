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

## Confirmed extension

The [expanded timing experiment](timing-expansion.md) failed its [first evaluation](timing-expanded-check.json). It verified 10,332 of 10,380 accepted keys, below the 99.6% requirement. Preserve that failure. The [subsequent registration](timing-confirm.md) fixed both thresholds at 0.98 before opening the next [2,718 independent examples](timing-confirm-check.json). No reference or production transcript from a recording enters the fit.

| Control measurements | Proposed | First veto | Confirmed extension |
| --- | ---: | ---: | ---: |
| Correct timed marks / accepted | 26,968 / 27,335 | 12,504 / 12,505 | 19,268 / 19,283 |
| Wrong spaces / verified gaps | 353 / 22,647 | 2 / 10,983 | 20 / 16,495 |
| Unread intervening marks | 0 | 0 | 0 |
| Negative windows triggered / 450 | 0 | 0 | 0 |
| Verified at or below 1 dB | 478 | 19 | 117 |
| Verified with hesitation | 1,687 | 4 | 223 |
| Verified with erratic timing | 739 | 0 | 29 |

The confirmed setting retains 13.84% of 139,257 expected marks. Of the 15 failed verifications, eight had incorrect extent, one had a wrong pulse and six had a different symbol. The weak group retains only 117 of 79,545 expected marks in 20 of 1,296 windows. All 117 match. The high precision among these agreements offers little assurance about a signal that did not survive the review. This is a single pair of readers on a difficult simulated grid, separate from the search and the other pairs. The numbers do not estimate total real-world recall.

Reconstruct the controls with `reader_controls` using `--first 908351 --cycles 6` under `WORK/reader-timing-more` and `--first 941231 --cycles 2` under `WORK/reader-confirm`. With the original O and P methods process the respective anonymous PCM sets, then check the individual digests in the [extended evidence package](readers-op-extension.json). Run `timing_extension` actions `prepare`, `fit`, `dev` and `check` before `timing_confirm --work WORK`. Keep all original and follow-up calibration material. Both independent readings are required even for candidates where the first attempt fails.

Use `pair_reads --pair op`, then `faint_field --timing --expanded` on the entire pack and `evidence_package --timing` before selecting clips. The report identifies the fitted model, its original test, the fresh confirmation and both actual limits. For overlap checks use [confirmed_field](confirmed_field.py) with the [resolution](resolve.py) arguments `--timing --exclude`, including every relevant prior selection. This verifies the confirmation against the full registered procedure, both ledgers and the evidence manifest before invoking the unchanged resolver.

### Where copy is lost

The [attrition study](reading_ceiling.py) matches each individual attempt one to one with the timed reference before imposing reporting thresholds. The [full counts](timing-ceiling.json) include both uncertain attempts and explicit abstentions. Each column counts correct timed symbols, including all pulse edges within 35 ms.

| Band or condition | Expected | At least one attempt | Both attempts | Both individually credible | Aligned | Proposed | Retained |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All | 139,257 | 58,593 | 40,421 | 31,511 | 31,412 | 26,968 | 19,268 |
| At most 1 dB | 79,545 | 10,970 | 3,136 | 870 | 876 | 478 | 117 |
| −8 dB | 19,876 | 80 | 0 | 0 | 0 | 0 | 0 |
| −5 dB | 19,894 | 789 | 74 | 2 | 2 | 0 | 0 |
| −2 dB | 19,869 | 3,143 | 599 | 88 | 90 | 28 | 0 |
| +1 dB | 19,906 | 6,958 | 2,463 | 780 | 784 | 450 | 117 |
| 5 and 9 WPM | 5,790 | 2,877 | 1,405 | 1,178 | 1,203 | 987 | 599 |
| 55, 68 and 80 WPM | 85,662 | 32,727 | 23,096 | 17,494 | 17,437 | 14,974 | 10,779 |
| Erratic | 20,205 | 5,530 | 3,179 | 1,324 | 1,322 | 739 | 29 |
| Hesitation | 16,454 | 5,958 | 3,351 | 2,416 | 2,412 | 1,687 | 223 |

“Both individually credible” counts the intersection of the readers' separately verified reports. “Aligned” measures agreement after averaging their paired edge estimates. A pair can pass the 35 ms error limit even if one edge previously fell just outside it. This explains small increases between those two columns.

At −8 dB these readers never even attempted the same correct mark. Changing the final acceptance test alone could not solve this. At erratic timings, hundreds of correct agreements did reach the last filter. Improving how the reader models uncertainty in the gap and the keying rhythm may help. The measurements are on already tuned simulated channels, so none of this attrition can be attributed to failing to find the carrier in a wide recording.
