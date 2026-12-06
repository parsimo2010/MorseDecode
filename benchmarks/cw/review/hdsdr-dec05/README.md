# Xiegu G7250 attic EFHW captures, December 5–6, 2026

The 40 m end-fed half-wave in the attic supplied both HDSDR RF recordings. The stereo files contain signed 16-bit I and Q at 48,000 frames/s. Their HDSDR headers give a 7.040 MHz center. The analysis covers both sides of that center, nominally 7.016–7.064 MHz. UTC below comes from the auxiliary WAV header. Each capture's sample clock determines all excerpt times.

| Capture | Start UTC | Original duration | Blind trial WAVs | Scored clips | Scored minutes | Occupied 100 Hz bins in scored set |
|---|---|---:|---:|---:|---:|---:|
| A | 2026-12-05 23:19:14.276 | 35 min 47.84 s | 1,198 | 230 | 12.66 | 25 |
| B | 2026-12-06 00:04:59.856 | 2 h 23 min 56.50 s | 7,954 | 1,050 | 55.63 | 69 |

The two captures add 1,280 scored passages totaling 68.30 minutes. The 100 Hz bins make it possible to look up an occupied frequency. A drifting carrier can cross a bin boundary and different senders can share a frequency. Scored time sums audio across simultaneous carriers. [All transcripts in capture order](transcripts.tsv) ? [Scored frequency inventory](scored-rf.csv) · [Catalog and references](../../corpus.json)

![Full-duration RF survey of both captures](rf-survey.png)

## How the references were selected

The short-file survey measured local peaks on a 5.86 Hz grid in 4.096 s integrations, followed 693 tracks and re-examined gaps outside the initial renders. The long-file survey used 20 Hz bins in five-second integrations and examined 9,000 carrier/time candidates in 432 overlapping-context analysis windows. A second search of uncovered intervals yielded 243 additional trial renders. A final 5 Hz survey checked 2,002 extra peak/time candidates and recovered `NEW` at 7.031955 MHz. Both readers split the two preceding isolated characters at ambiguous gaps. Search ledgers include stationary tones, images and digital transmissions. The longer capture contains regularly recurring multitone bursts around 7.048–7.050 MHz. Fading, signal overlap, partial characters and threshold sensitivity limit the recoverable CW.

One reader per capture froze its timed RF copy. A separate blind reader received only anonymous mono audio and intended pitches. It measured the received tone and timed elements at multiple bandwidths. Selection required contiguous agreement on element patterns, character boundaries and intervening spaces. Additional checks compared the keyed signal to nearby frequencies, inspected key-up intervals in the source IQ for missed weak marks, and compared alternate demodulation thresholds. Targeted hand copies preserve unusual literal keying and resolve some deep fades. Other disagreements split the scored interval or excluded it. Overlapping source times with coincident keying were screened across render frequencies. The two captures share a development split group. The production decoder was run after the reference selection.

The audit records each accepted excerpt's trial ID, physical start time, frame range, timing estimate and the letter indices in both reads. In a dual-hand decision the first index refers to the flattened first hand copy and the second to the specified blind range. Each rejected trial has a disposition. The evidence archive contains both frozen copies, uncertain machine suggestions, mark times, independent hand reads, RF vetoes and survey ledgers. The local anonymous WAVs and intermediate files are under `recordings/work-dec5/`. [Accepted excerpts](decisions.jsonl.gz) · [Trial dispositions](trial-dispositions.jsonl.gz) · [Overlap exclusions](overlaps.jsonl.gz) · [Evidence and analysis scripts](review-evidence.tar.gz)

## Decoder challenges

- At nominal 7.031 MHz the two dits of I and the individual elements of FB remain visible at roughly 55 WPM. A short fade soon afterward obscures further keying. Another transmission on this frequency mentions a 60 WPM QSO. The measured dit duration and the number in the message are distinct observations. [`I FB`](../../audio/hdsdr-dec06-b01122-32.wav) · [`QRQ QSO AT 60`](../../audio/hdsdr-dec06-b01008-19136.wav)
- At nominal 7.059 MHz the sender uses about 10 WPM element timing. Inter-character gaps span roughly 0.6–1.0 s in the excerpt, and the word gaps cluster around 1.2 s. A fixed five-dit word threshold inserts extra spaces. [`AGE HR IS 73`](../../audio/hdsdr-dec06-b05306-0.wav)
- A fast sender keys `PADBLE`. Two readers independently found a dash and three separate dits in the B following D. This passage also contains a weak first dit in `ADJUST`. [`OUR WERE RIGHT ABOUT THAT PADBLE AND AINT NO ADJUST AND ALSO NO DIRT IN`](../../audio/hdsdr-dec06-b00645-0.wav)
- On 7.043926 MHz an interfering line sits about 284 Hz above the intended carrier. In the scored audio, the line near 961 Hz exceeds the 675 Hz target in about 28% of 128 ms analysis frames while standing at least 7 dB above its local spectral floor. The spectrogram shows the line continuing through pauses in the Morse. [`Y HW?`](../../audio/hdsdr-dec05-a00839-96448.wav)

![Measured interference, rapid keying and irregular spacing in three excerpts](keying-and-interference.png)

## Replaying a render

The scored WAVs are mono 8 kHz, 16-bit PCM with fixed gain per parent render. The corpus uses 18 nominal pitches spanning 445–960 Hz and 13 full filter widths spanning 135–850 Hz. The short file uses Hann, Hamming and Blackman windowed FIR filters with 109, 165, 241 or 371 taps. The long file uses Butterworth magnitude orders 2 through 8. FIR widths are measured at half amplitude and Butterworth widths at half power. Positive `filter_center_minus_signal_hz` places the passband center above the nominal signal pitch. Of the 1,280 scored clips, 1,042 have an off-center target. The signed offsets range from -178.5 to 254.2 Hz.

To locate a clip in the native IQ, add six times its `start_frame` or exclusive `end_frame` to `channel.capture_start_frame`. The catalog records both the original IQ hash and the full render WAV hash, plus a PCM digest for every scored interval. The SQLite export includes filter parameters and per-clip measurements in `recordings.channel_json`. Frequency values are nominal. No independent RF calibration is recorded.

Run `python benchmarks/cw/review/hdsdr-dec05/verify_renders.py recordings` from the checkout to verify every new PCM digest directly from the original IQ. The HDSDR wall-clock stop times exceed sample-derived durations by about 0.21 s and 0.80 s respectively. Use the frame bounds for alignment. The portable benchmark bundle, including `corpus.sqlite3`, is under `recordings/benchmark-bundle/`.

## Decoder replay

After the references were locked, the shared decoder at `89ca669` copied 1,171 of the 1,280 new passages exactly. Across 8,383 normalized reference characters it made 271 edits (3.23% CER). The updated decoder copied 1,208 exactly with 118 edits (1.41% CER). The field regression budgets record the updated edits per clip. These totals cover the new development passages. [Full-corpus results and real-time cost](../../../../docs/decoder-benchmarks.md)
