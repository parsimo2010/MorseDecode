# What the additional timing readers recovered

The [registered repeat](timing-confirm.md) passed on the [new 2,718 simulations](timing-confirm-check.json). We kept the 0.98 mark and gap cutoffs. The final pass retained 19,283 keyed characters with 19,268 correct on text and every pulse boundary. Twenty of 16,495 internal word-boundary decisions were incorrect. No evidence of a skipped intervening character survived and none of 450 negative controls triggered. This measures the accepted part of a known simulation. Only 13.84% of all 139,257 intended symbols were verified.

| Condition | Verified / accepted | Intended |
|---|---:|---:|
| 5 or 9 WPM | 599 / 601 | 5,790 |
| 55 to 80 WPM | 10,779 / 10,788 | 85,662 |
| Variable dash weight | 2,000 / 2,002 | 19,863 |
| Swing | 1,331 / 1,332 | 20,427 |
| Erratic timing | 29 / 30 | 20,205 |
| +1 dB | 117 / 117 | 19,906 |
| −2, −5 or −8 dB | 0 / 0 | 59,639 |

The categories overlap. SNR here is the controlled nominal key-down level. The per-clip estimates from a field recording depend on filtering, local noise, interference and which marks the readers heard. The low recall on weak, erratic copy remains a reason to keep all failed attempts and to try independent readers.

## HDSDR

O and P received every anonymous window in the [primary](primary-op-read-lock.json), [deep](deep-op-read-lock.json), [intermittent](transient-op-read-lock.json), [burst](burst-op-read-lock.json) and [drift](hdsdr-drift-op-read-lock.json) searches. All reference decisions used measured marks on 8 kHz audio. The [source-clock overlap check](accepted/hdsdr-timing-selection.json) retained 2,873 additional clips containing 7,111 keyed symbols before the direct check. This includes 117 development and five guard clips which cannot enter training.

A separate pair of blind readers inspected a [96-clip draw](spot13/draw.json) of the training additions. The draw included all eight measured at or below −5 dB and the sole [alternating-tone flag](accepted/hdsdr-timing-screen.json). Each reader produced a [sealed first copy](spot13/9.jsonl) or [independent second copy](spot13/0.jsonl) before seeing any other evidence. They supported 76 complete copies, had unresolved doubts in 11 more and differed from each other or from the proposed reference on nine. The [decisions](spot13/audit.json) preserve the literal disagreements. All 20 doubtful cases join the [cumulative exclusions](spot13/withhold.json). The confirmed additions through this stage are 2,853 passages and 7,061 keyed symbols. The targeted sample is enriched for difficult cases and is unsuitable for estimating an overall error rate.

Two clips in the draw had exchanging tones separated by 200 Hz on a 10 ms grid. The original screening window could not separate these rapid changes. Both were withheld. The [per-source table](all-recording-summary.csv) is cumulative and will change with later checks. Reproduce this audit with the following commands on the original proposed cuts.

```sh
python -m benchmarks.cw.review.dec12.direct_sample WORK/hdsdr-timing-clips draw.json --below -5 --count 96 --seed 768373
python -m benchmarks.cw.review.dec12.direct_review hdsdr-timing WORK/hdsdr-timing-clips spot13 --subset draw.json --after spot12
```
