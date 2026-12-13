# Independent irregular timing readers

Two new methods J and K read the same anonymous channels independently. The sealed challenge ledgers reproduced byte for byte from frozen source. See [source hashes](readers-jk.json), [design](swing-study.md), [calibration](swing-development.json) and [fresh confirmation](swing-check.json). The release carries the source archives and calibration evidence.

On 2,718 reserved challenge windows, the pair retained 18,444 of 138,925 timed keys. 18,428 matched in symbol and extent (99.91% precision, 13.26% verified recall). Eleven of 15,098 intervening spaces or joins were wrong. No accepted passage skipped a transmitted key within its span. None of the 450 negatives triggered. The rule passed the registered tests. These are conditional results after abstention and agreement. They do not estimate how much off-air Morse is found, or measure CWformer.

| Overlapping subset | Correct | Kept | Present |
| --- | ---: | ---: | ---: |
| Slow | 739 | 740 | 5,831 |
| Fast | 10,819 | 10,832 | 85,654 |
| Bug | 1,418 | 1,421 | 19,945 |
| Hesitation | 698 | 699 | 16,441 |
| Erratic | 112 | 114 | 19,793 |
| Swing | 1,380 | 1,381 | 20,400 |
| At most 1 dB | 101 | 101 | 79,441 |
| −5 or −8 dB | 0 | 0 | 39,721 |

In particular, heavy irregularity remains difficult even on correctly tuned signals. Requiring a second timed copy leaves almost all of the weakest cases unresolved. Other readers with longer integration are tested separately. All field proposals still go through overlap removal, waveform checks and blind spot checks.

## Additional on-air copy

The five searches yielded 624,986 blinded HDSDR waveforms. With the earlier accepted mark intervals held fixed, the [additional J/K review](accepted/hdsdr-swing-selection.json) produced 3,667 candidate excerpts. Two fresh readers measured [the same 80 anonymous waveforms](spot17/draw.json) before seeing the initial transcript, the original frequency or each other's copy. They independently traced local marks and gaps and checked carrier phase, fading and nearby tones. See the [first](spot17/gg.jsonl) and [second](spot17/hh.jsonl) sealed readings and the [full decisions](spot17/audit.json).

The draw included all 12 training excerpts measured at or below −5 dB in 250 Hz, all seven [interference flags](accepted/hdsdr-swing-screen.json) and a stratified sample of other conditions. Both readers confirmed eleven of those twelve faint readings. One apparent pair of letters in the flagged subset came from a tone moving between about 638, 659, 680 and 700 Hz. Three of six slow cases differed over word breaks of 5.1 to 7 units, and a fourth was ambiguous. The five other unsampled clips at or below 10 WPM had estimated median letter gaps from 1.8 to 3.4 units. This small targeted sample cannot determine the rate of mistaken spacing for other operators.

Withhold all eight disputed and five uncertain excerpts. The remaining 3,654 passages add 8,347 keyed symbols. Of the 3,629 with an SNR estimate, 790 were at or below 5 dB, including 84 at or below 0 dB. Seven estimated speeds were at most 10 WPM, and 94 exceeded 40 WPM. Of 3,135 with estimated element jitter, 279 exceeded 10%. These are selected, agreed short passages. The review does not resolve every isolated character or the missing context of short gaps.

```sh
python -m benchmarks.cw.review.dec12.direct_sample WORK/hdsdr-swing-clips draw.json --below -5 --count 80 --seed 786117
python -m benchmarks.cw.review.dec12.direct_review hdsdr-swing WORK/hdsdr-swing-clips spot17 --subset draw.json --after spot16
```
