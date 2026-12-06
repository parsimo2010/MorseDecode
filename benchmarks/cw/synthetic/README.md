# Paired synthetic CW stress tests

This catalog contains 516 synthetic WAVs totaling 41.40 minutes. It has 43 field parents from 10 physical IQ captures and two capture split groups, with all 12 conditions available on every parent. The target comes from a reviewed, on-air development clip. All descendants of a parent share its literal text, capture and split group. Use the original field WAV as the control and report these scores separately from field accuracy. For a train/test split, keep the parent, all derivatives and other recordings in its capture group together. [Synthetic catalog](corpus.json) · [Field parent IDs](parents.tsv)

## Conditions

| Condition ID | Change to a single field parent |
| --- | --- |
| `noise-4db`, `noise-0db`, `noise-m2db` | Add receiver-filtered Gaussian noise to reach +4, 0 and −2 dB measured SNR in 250 Hz. |
| `qrm-m6db`, `qrm-0db`, `qrm-p6db` | Introduce the same independently keyed interfering message at −6, 0 and +6 dB relative to target key-down power. |
| `qrm-weak` | Add the equal-level interferer to the +4 dB noise control. The target-to-noise level is measured before the second station enters the mix. |
| `slow`, `fast` | Change character speed to a nominal 8–12 or 53–64 WPM, retaining the original audio pitch. |
| `irregular` | Increase or decrease each original mark and gap duration by a seeded 19–28%. |
| `irregular-noise` | Add receiver-filtered noise to the same irregular timing, targeting 3 dB SNR. |
| `slow-irregular-noise` | Combine slow speed, uneven element timing and noise, targeting 1 dB SNR. |

## Saved WAV review

Spectrograms of all 516 saved WAVs were reviewed alongside their parents. Across 172 QRM mixtures, 99.36–100% of the added station’s measured spectral energy was in the intersection of the two passbands. Carrier separation took six values from 65 to 167 Hz. The competing signal overlapped 25.3–51.7% of the target’s key-down time. Subtracting the matching field or noisy control from each level-adjusted WAV recovered the equal-level interfering waveform within −74.6 dB RMS in every pair. A field control retains its original ambient signals.

All calibrated noise copies reached their nominal 250 Hz SNR within 0.1 dB. Forty-two parents used the same noise realization at every level. One parent required a second noise draw at 0 and −2 dB to satisfy the separate component-level check. All 215 time-warped copies had carrier shifts of 1.95 Hz or less. The fast copies measured 52.7–64.0 WPM, and the uniform slow copies measured 8.0–12.0 WPM. The slow, irregular, noisy copies measured 7.8–13.3 WPM with 10.3–23.8% element jitter and 0.9–1.1 dB SNR. Every warped copy retained all measured elements and ordered element, letter and word gap populations where present.

In the six panels below, compare the timing against the horizontal axes in seconds. In the original, the target near 873 Hz keys `9YL 5NN` at 28.9 WPM. The accelerated version measures 54.5 WPM. The 756 Hz station enters below the target in the right-hand QRM panels. [Original field WAV](../audio/gqrx-20261129-180053-1a87ce6766d5-4592.wav) · [Equal-level QRM](audio/syn-33032ddd5857-qrm-0db-0.wav) · [Noise and QRM](audio/syn-33032ddd5857-qrm-weak-0.wav) · [Fast copy](audio/syn-33032ddd5857-fast-0.wav) · [Slow, irregular, weak copy](audio/syn-33032ddd5857-slow-irregular-noise-0.wav)

![Spectrograms of the field parent and five paired synthetic variants](review-examples.webp)

## How the audio was checked

CWNet's generator provided a reference for receiver filtering, competing signals and keying variation. This suite constructs paired interventions on the measured envelopes and receiver audio of the field parents. [CWNet generator at the revision consulted](https://github.com/parsimo2010/CWNet/blob/afdee4e/morse_generator.py)

Parent selection uses the checked-in audio and receiver metadata. Eligible clips contain 6–24 transcript characters and 2–10 seconds of audio, with complete original mark measurements and a catalog SNR of at least 17 dB. Parents are visited in a seeded hash order. Each capture contributes at most five passages and each accepted passage has a distinct transcript and RF at least 120 Hz from the other selected passages in its capture. The selection requires that every condition can be rendered and measured for that parent. This cohort therefore emphasizes passages where a controlled intervention can be verified.

**Interference.** The second transmitter keys one of eight literal Morse messages at 19–35 WPM. It starts after the target’s third element, uses 8 ms raised-cosine smoothing and shallow amplitude fading, and passes through the parent’s windowed FIR or Butterworth magnitude response. The generator intersects the original receiver band, including its recorded center offset, with the reference decoder’s 400–1000 Hz band. It chooses the competing carrier at least 32 Hz inside that intersection. Per-WAV QA subtracts the aligned parent or noisy control after PCM quantization, measures the added station’s spectral peak and key-down power, checks its presence above the clean receiver background, and counts overlap during target key-down time. A stronger interferer can attract a decoder’s automatic pitch lock. The scored target is always the station present first.

**Noise.** The same receiver response filters the added Gaussian noise. A level search measures each final PCM mix at the original target mark and gap interiors, using the field catalog’s 250 Hz SNR estimator. QA also measures the parent key-down signal against the sum of its native floor and the added-noise component separately, and checks how much added noise falls inside the original receiver width. Per-render common gain leaves room before PCM clipping. The resulting SNR during competing keying includes interference energy in the 250 Hz band. Use `relative_key_down_db` for the two transmitters’ level difference.

**Speed and spacing.** The generator measures every dot and dash in the original waveform, extracts its complex keying envelope and changes the times of the measured edges. It remodulates at the original carrier and filters the altered keying through the original receiver response. The background is assembled from crossfaded samples of that clip’s key-up intervals, played at their native sample rate. This retains recorded mark shapes, local fades and receiver noise. On each clean warp, QA redetects every element, compares its edge times with the requested mapping, checks dot/dash classification and measures character and word gap separation. Noisy variants inherit these measured edge times. The sped-up and slowed-down clips represent controlled changes to the same keyed passage and do not establish how operators at those speeds naturally send.

**Lineage and evidence.** Each recording has `synthetic: true`, a `derivation` object containing its parent IDs and digests, capture digest, split group, transform and parameters, and a SHA-256 of the entire WAV. Each clip has the reference, PCM digest, conventional timing and SNR measurements, and its QA results. `qa.mark_edges_ms` lists target key-down intervals in reading order on the saved WAV’s time grid. For mixtures these are the known clean component’s intervals. `qa.common_pcm_gain` is the scale applied to the whole mix before rounding to signed 16-bit PCM. Additive level controls simulate linear reception; they inherit any AGC or distortion already present in the original audio.

An independent check fitted the parent gain from the target-only opening and subtracted the matching control from each saved QRM WAV. Across all 172 mixes, at least 99.76% of competitor energy fell inside the physical receiver filter and 99.43% inside its intersection with 400–1000 Hz. Competitor pitch separation was 64.6–167.5 Hz, relative level was within 0.42 dB of the request, and 25.4–51.5% of target key-down time overlapped the other station. Reading the isolated interferer in all 43 weak mixtures recovered the declared message prefix through the last complete character. The median within-mark pitch shift in each of the 86 speed-only copies was at most 1.31 Hz.

## Replay and reproduce

### Decoder results

MorseDecode's default, untuned 20 ms streaming replay used the same 43 transcripts in every row, totaling 390 reference characters per condition. The decoder copied all 43 original field controls exactly. These paired development results isolate the effect of each intervention on this cohort.

| Audio presented to the decoder | Character edits / 390 | Character accuracy | Exact clips / 43 |
| --- | ---: | ---: | ---: |
| Original field parents | 0 | 100.00% | 43 |
| Noise, +4 dB SNR | 75 | 80.77% | 16 |
| Noise, 0 dB SNR | 313 | 19.74% | 0 |
| Noise, −2 dB SNR | 362 | 7.18% | 0 |
| Competing CW, 6 dB weaker | 0 | 100.00% | 43 |
| Competing CW, equal level | 192 | 50.77% | 19 |
| Competing CW, 6 dB stronger | 346 | 11.28% | 0 |
| Equal-level CW over a +4 dB SNR control | 283 | 27.44% | 4 |
| Slow, pitch preserved | 0 | 100.00% | 43 |
| Fast, pitch preserved | 52 | 86.67% | 27 |
| Irregular timing | 38 | 90.26% | 20 |
| Irregular timing with +3 dB SNR | 283 | 27.44% | 1 |
| Slow, irregular timing with +1 dB SNR | 361 | 7.44% | 1 |

All twelve conditions together produced 2,305 character edits in 4,680 reference characters and 174 exact clips out of 516. The table gives each intervention equal weight. Tracking the intended signal when a competing station reaches equal power is an open decoder issue. [Target acquisition with simultaneous CW](https://github.com/parsimo2010/MorseDecode/issues/20)

Run the following from the checkout to replay with MorseDecode and check the group scores with the portable scorer. A synthetic export includes the parent lineage and per-clip QA in both the JSON catalog and SQLite.

```sh
python tests/recordings.py --catalog benchmarks/cw/synthetic/corpus.json --predictions synthetic-predictions.jsonl
python benchmarks/cw/benchmark.py --catalog benchmarks/cw/synthetic/corpus.json score synthetic-predictions.jsonl --groups
python benchmarks/cw/benchmark.py --catalog benchmarks/cw/synthetic/corpus.json export synthetic-bundle
```

### Regenerate the audio

Install the checkout’s Python development dependencies. The following command rebuilds the frozen cohort, including the WAVs and the catalog, in a new directory. The generator verifies each written WAV against its declared PCM hash. Replaying the frozen parent list reproduced all 516 WAVs and the complete catalog byte for byte. The checked-in render used NumPy 2.5.5 and SciPy 1.18.1.

```sh
python -m benchmarks.cw.synthetic.generate --output synthetic-replay
```

Use `--select` with a new destination to search the current field catalog for a new deterministic cohort. The parent selection, levels, messages and random variation are independent of the decoder’s predictions.
