# How much low-power copy survives blind agreement?

Y and Z developed independent approaches on anonymous audio and their own simulated signals. Y estimates the probability of keying, cancels nearby interference and examines sequences of pulses. Z measures the coherence of a drifting carrier across physical marks and gaps. Both ran the [reserved challenge](quiet-study.md) blind. Both complete compressed ledgers reproduced byte for byte when rebuilt from the [source archives](readers-yz.json). The calibration and field methods do not see CWformer. This work is for verifying labels.

The [initial control result](quiet-check.json) failed on one omitted character. Following the [registered change](quiet-retest.md) to interrupt copy at word gaps and long pauses, the [independent repeat](quiet-repeat-check.json) passed with 10,651 of 10,659 accepted keys matching both text and individual pulse boundaries. The accepted groups have one wrong space among 7,968 tested, no omitted keys, and zero detections on 675 negatives. Of the accepted symbols at or below 1 dB, 465 of 466 verified. The [complete control ledger](readers-yz-repeat.json) includes the other attempts.

| Simulated reception | Sent | Both attempted correctly | Both independently confident and correct | Verified in proposed groups | Verified after veto |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 208,357 | 47,319 | 31,522 | 23,897 | 10,651 |
| −8 dB | 29,966 | 236 | 41 | 12 | 0 |
| −5 dB | 29,628 | 1,291 | 378 | 141 | 0 |
| −2 dB | 29,702 | 3,513 | 1,632 | 741 | 50 |
| +1 dB | 29,792 | 6,360 | 4,049 | 2,569 | 415 |
| +5 dB | 29,817 | 9,603 | 6,685 | 4,806 | 1,619 |
| +12 dB | 29,693 | 13,894 | 9,822 | 8,195 | 4,556 |
| +23 dB | 29,759 | 12,422 | 8,915 | 7,433 | 4,011 |
| 5 or 9 WPM | 8,779 | 2,886 | 2,199 | 1,742 | 796 |
| 55 to 80 WPM | 128,409 | 19,598 | 10,235 | 7,110 | 2,521 |
| Bug | 29,868 | 3,464 | 2,027 | 1,212 | 99 |
| Erratic | 29,986 | 2,613 | 1,071 | 367 | 4 |

Measured this strictly, the pair recovers only 5.11% of intended keys in a challenging mixture. There is a large loss before both readers identify a pulse sequence and further loss from requiring sufficient evidence for a reliable label. In particular the first two rows below −2 dB illustrate why silence in a benchmark index cannot establish the absence of keying. Unchanged background coincidences in the [finder tests](drift.md) and the faster senders contributing many more symbols per window make comparisons across studies particularly sensitive to denominators.

## Reproduction

From the repository root use the [control generator](reader_controls.py) and each reader's included instructions. For the 2,718 sealed examples, use the `--match` option in [independent_copy](independent_copy.py) with the [reader digests](quiet-methods.json). The two ledgers, from the same source and compiler configuration for all packs, go under `WORK/reader-y/` and `WORK/reader-z/` as `NAME-reads.jsonl.gz`. The three control packs named reader-quiet-more, reader-quiet and reader-low-retest use the following commands. The fitting step needs scikit-learn. Leave the supplied locks unchanged and check any rebuilt outputs against them.

```sh
python -m benchmarks.cw.review.dec12.reader_controls WORK/reader-quiet-more --first 961471 --cycles 6
python -m benchmarks.cw.review.dec12.reader_controls WORK/reader-quiet --first 928351 --cycles 2
python -m benchmarks.cw.review.dec12.reader_controls WORK/reader-low-retest --first 1083123 --cycles 3
# Run both independent readers on each anonymous pack as described above.
python -m benchmarks.cw.review.dec12.quiet_review prepare --work WORK
python -m benchmarks.cw.review.dec12.quiet_review fit --work WORK
python -m benchmarks.cw.review.dec12.quiet_review dev --work WORK
python -m benchmarks.cw.review.dec12.quiet_review confirm --work WORK
python -m benchmarks.cw.review.dec12.quiet_evidence WORK ASSETS
python -m benchmarks.cw.review.dec12.quiet_retest WORK ASSETS
```

The primary pack of field attempts uses just `reads.jsonl.gz` in each reader's folder. The other inputs use the pack prefix. Run `quiet_field judge --work WORK --readers WORK --assets ASSETS --packs PACK` for each pack, then `quiet_field resolve` with all previous overlapping selection folders as exclusions.
