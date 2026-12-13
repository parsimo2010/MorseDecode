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
