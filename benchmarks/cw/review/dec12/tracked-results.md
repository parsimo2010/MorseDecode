# Carrier tracking with conservative word breaks

The [first check](tracked-retest.md) failed on an omitted mark group and on weak-signal accuracy. Repeated the more conservative comparison on four complete fresh cycles after locking the revised thresholds. The [5,436-window check](tracked-repeat-check.json) passed. The [frozen archive](readers-rs-repeat.json) records each reading, the generated reference and each decision. All percentages here measure the acoustic reviewers on controls. No CWformer predictions were involved.

| Category | Sent | Retained | Timed and spelled correctly |
| --- | ---: | ---: | ---: |
| All | 278,025 | 16,117 | 16,106 |
| −8 and −5 dB | 79,474 | 0 | 0 |
| −2 dB | 39,666 | 37 | 37 |
| +1 dB | 39,683 | 288 | 288 |
| 5 and 9 WPM | 11,610 | 773 | 768 |
| 55 to 80 WPM | 170,872 | 7,785 | 7,781 |
| Erratic | 39,990 | 6 | 6 |

The 4,095 retained passages had 12,018 tested internal gaps with one error, no intervening omitted symbol and no detections in the 900 negatives. Four symbol, four internal timing and three extent errors remained. The overall 99.93% conditional precision went with just 5.79% verified recall. At 5 and 9 WPM together that recall was 6.62%, compared with 2.15% in the first [fixed-frequency check](integrated-results.md) on a different set. See [the earlier study](tracked-retest.md) for a same-audio comparison of raw attempts.

Rebuild the [original M and N readers](integrated-methods.json) and use [tracked_methods.py](tracked_methods.py) to install the independent front ends in the same work directory. Use [reader_controls.py](reader_controls.py) to remake the original development and test cases and the 1345907 four-cycle repeat. Run [carrier_tracking.py](carrier_tracking.py) independently with side `r` and `s`, its respective frozen folder, the anonymous WAV folder and the destination ledger. See [the control driver](tracked_review.py) for preparation, fit, development, confirmation, matched baseline and archiving. Run [tracked_retest.py](tracked_retest.py) against the fresh ledgers. Only this last rule can authorize [field adjudication](tracked_field.py) for this experiment. As elsewhere, the five survey passes contain overlapping views and other transmissions. Keep distinct readings of the same carrier out of the clip count.
