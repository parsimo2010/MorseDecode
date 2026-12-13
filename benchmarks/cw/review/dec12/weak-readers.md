# Independent faint-signal readers

Two fresh-context readers developed independent methods on anonymous 8 kHz waveforms with no production model, reference text, file map or access to each other. Both run offline. G estimates a changing carrier at 400 complex samples per second and uses a bank of 67 time scales, phase evidence, local occupancy and whole-symbol hypotheses. H tracks a narrow frequency ridge, integrates a complex pilot and marginalizes alternating marks and spaces over 64 speeds with both regular and elastic timing. Each keeps timed uncertain attempts. No lexical prior can promote an observation.

The [source and calibration manifests](readers-gh.json) include the original implementations, each reader's own simulated study and the two locked blind ledgers. Both readers were frozen before running the [2,718 shared challenges](reader-control-evidence.json). The [parallel adapter](independent_copy.py) reproduced both compressed challenge files byte for byte. Off-air comparisons run on the full anonymous window, independently of success or failure of earlier readers.

## Veto on shared challenges

In the first 1,359 simulations only, use the true key pattern and times to check each proposal. Learn a veto on 6,344 matched key observations including 6,119 verified keys. Additional inputs include independent reader confidence, coherent energy on the mark and in adjacent silence, stability of carrier phase, and physical timing agreement. A score below 0.992 removes the observation. The procedure can never insert a missing mark. An unresolved space or an interrupted read breaks the passage. Short fragments require stronger acoustic support and a higher score. This postprocessing is for deciding which training labels merit consideration. It is absent from CWformer.

The [held-back 1,359 simulations](faint-check.json) start with seed 796359. The denominator for recall is 69,363 keyed symbols. The negative set includes 225 unkeyed windows, nearby transmitters, keyed frequency shifts, impulses, noise and steady carriers. All readers were tested on the same realizations. An error includes disagreement in timed key evidence.

| Stage | Verified / accepted | Wrong gaps / tested | Negative windows with a detection | Verified / accepted at ≤1 dB |
| --- | ---: | ---: | ---: | ---: |
| G credible | 12,373 / 14,164 | 209 / 9,772 | 0 | 2,661 / 3,276 |
| H credible | 8,340 / 10,594 | 251 / 6,364 | 12 | 1,935 / 2,740 |
| Proposed agreement | 4,819 / 5,031 | 55 / 3,988 | 0 | 858 / 919 |
| After veto | 2,696 / 2,703 | 2 / 2,429 | 0 | 162 / 162 |

The final 99.74% precision comes with just 3.89% recall before removing overlaps with other passes. Only 162 of 39,581 intended weak keys survive. The check recovered 17 keys at −2 dB and none at −5 or −8 dB. The other 145 weak keys were at +1 dB. In the simulated speed extremes, 154 passed at 9 WPM, none at 5 WPM and 15 at 80 WPM. Neither simulated bug nor strongly erratic sending yielded retained keys. Two incorrect keys in the eight accepted under hesitation illustrate the risk of conclusions from small cells. This benchmark is deliberately punishing. It shows a severe transcription bottleneck even when a search delivers the correct frequency. High search recall alone cannot guarantee reference coverage. The precision here describes these controls only.

## Reproduction

Generate both cycles with `python -m benchmarks.cw.review.dec12.reader_controls WORK/reader-new --first 795000 --cycles 2`. Use the compiled readers as documented in the source archives. The [ordered adapter](independent_copy.py) takes a reader letter, method directory, anonymous input folder and fresh output file. Pass `--expect 2718` and the corresponding `--match` digest from the frozen challenge. The two ledgers go in `WORK/reader-g` and `WORK/reader-h` as `reader-new-reads.jsonl.gz`. Use Python 3.14 with NumPy and SciPy.

Run `python -m benchmarks.cw.review.dec12.faint_review ACTION --work WORK` with `prepare`, `fit` and `check` in order. Fitting also uses scikit-learn. Keep the exact [veto](faint-veto.json), [checks](faint-check.json) and script. For each off-air pack run both independently, use `pair_reads --pair gh`, then `faint_field` to produce the proposal and decision ledgers for every non-control window. Use `resolve --faint --exclude` with all relevant previous selections to exclude prior copy and disputed fragments. The selection and extraction code records the source clock, reader IDs, individual witnesses and confidence. Checksums for preserved field attempts and rejections accompany each pack.

## Full field runs

The [primary G and H lock](primary-gh-read-lock.json) covers all 134,862 first-pass channels and 1,176 hidden controls. The [evidence manifest](primary-gh-evidence.json) identifies the frozen attempts, including uncertain readings. Each window can contain the same signal as neighboring frequency or time windows. Even a surviving pair of readings is only a proposal until same-station overlap checks and the comparison against earlier verified intervals are complete.

On the [intermittent pack](transient-gh-read-lock.json), G and H each attempted every one of the 118,523 anonymous field channels and 672 controls. At least one provisional character was recorded in 22,307 and 27,286 field channels, respectively. The [sealed ledger](transient-gh-evidence.json) retained 46 short groups with 196 keys in 27 field channels before removing overlaps. Most spectral hits on this pass did not yield a reliable paired reading.

## Incremental HDSDR intervals

The five complete G and H passes added 3,049 candidate clips after [removing overlaps](accepted/hdsdr-faint-selection.json). The [direct draw](spot12/draw.json) includes all 37 training candidates with estimated SNR at or below −5 dB and all five [alternation flags](accepted/hdsdr-faint-screen.json), with one clip in both categories. Two fresh readers inspected each of these 41 and 55 more anonymous WAVs. In the [adjudication](spot12/audit.json), the exact strings agreed on 94 of 96 clips, including 22 with residual uncertainty. Both readers supported 72 confidently. Withhold all 24 doubtful or disputed cases. This draw deliberately oversamples difficult clips.

The 3,025 retained intervals include 2,946 training, 77 validation and two guard examples. SNR could be estimated in 3,009. There were 1,652 at or below 5 dB, 362 at or below 0 dB, 76 at or below −3 dB and 26 at or below −5 dB. In the last category, 25 have two additional direct training readings and one belongs to validation. The lowest estimate of −19.9 dB includes a much stronger nearby carrier. A keyed carrier with a weak desired-to-interference ratio can be audible in a narrower band. Do not compare that number directly with a simulated white-noise injection.
