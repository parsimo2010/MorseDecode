# November 29, 2026 off-air CW review

Eight captures contain 48 minutes 26 seconds of original RF time. The 3,943 scored passages contribute 198.7 minutes summed across carriers. Some stations transmit simultaneously. All passages use original off-air keying and fixed-gain rendering at 8 kHz mono. Contest calls and short exchanges recur throughout the captures. The new clips contain 1,581 distinct reference strings. This batch belongs to the development split.

| UTC start | Receiver | Input rate (samples/s) | Amateur bands available | Scored passages | Scored audio |
|---|---|---:|---|---:|---:|
| 14:45:44 | RTL-SDR | 125,000 | 20m | 133 | 6.5 min |
| 14:50:19 | RTL-SDR | 125,000 | 40m | 212 | 8.9 min |
| 17:04:36 | RTL-SDR | 125,000 | 20m | 1,280 | 63.3 min |
| 17:36:39 | LibreSDR | 10,000,000 | 20m, 30m, 40m | 466 | 24.7 min |
| 17:42:13 | LibreSDR | 10,000,000 | 15m, 17m, 20m | 642 | 30.9 min |
| 17:51:46 | LibreSDR | 625,000 | 15m | 333 | 17.6 min |
| 18:00:53 | LibreSDR | 625,000 | 20m | 484 | 23.8 min |
| 18:06:48 | LibreSDR | 625,000 | 15m | 393 | 23.1 min |

## How to use the data

The scored WAVs are in the [main corpus](../../corpus.json). The source raw and normalized SigMF files are local. [Capture coverage and reproduction package](iq-coverage.md) · [Measured interference and isolation test](interference.md)

The new passages include 2,785 from 20 m, 928 from 15 m, 226 from 40 m, and four from 17 m. The 30 m search yielded no sufficiently clear passages. The audio uses six nominal pitches (485, 560, 625, 710, 795 and 865 Hz), six full filter widths (160, 210, 270, 350, 455 and 600 Hz), and Hann, Hamming and Blackman FIR windows.

The raw filenames contain the hardware center frequency. The nominal RF center used here is hardware center minus 125.005 MHz, with approximately ±5 kHz uncertainty. Each clip's catalog frame indices are relative to the anonymous 8 kHz render. To recover physical source time, add `channel.render_start_capture_seconds` to the frame index divided by 8000. The channel also records the receiver, original SHA-256, IQ normalization, RF carrier, filter window, filter width, pitch, and manual review provenance. For train/test partitioning keep recordings from the same session together. Recurring calls, repeated exchanges and overlapping RF windows can otherwise make apparent generalization misleading.

## Reference transcription

Readers worked from anonymous WAVs and acoustic measurements. The production decoder was withheld during reference selection. A and B froze independent acoustic copies of every candidate. Manual reads included direct waveform inspection and literal hand transcription of measured dots, dashes and gaps. An additional blind reader checked selected passages. Some references deliberately start or end within words at complete character boundaries, including unconventional calls and cut numbers. Timing or spacing disagreements split a passage or excluded it.

[Per-clip decisions](decisions.jsonl) store the anonymous source ID, measured marks, acceptance method, timestamps, and clip ID. The manual field identifies the manual reader supporting the scored span. A, B and C refer to agent-inspected passages, coordinator to a coordinator hand copy, and marks-A / marks-C to a hand copy of the full element sequence with per-occurrence timing inspection. Each has a corroborating acoustic copy. Overlapping accepted material from the same RF and capture was reconciled on physical time. The review also compared corresponding key edges across separated RF features to suppress image copies. Different transmissions of the same call remain separate examples.

One example contains four well-separated dits in H and five later in the same phrase. The literal result is **HNN A5**, a sequence also audible at the end of **K2OY HNN A5** from the same nominal RF frequency. [Measured envelope](literal-copy.png) · [Listen to the K2OY passage](../../audio/gqrx-20261129-170436-7f6ac21b0de8-2432.wav)

The 10,476 candidate WAVs and full machine-assisted first copies include noise, neighboring carriers, overlapping renderings and uncertain text. Their presence in the local archive is a record of coverage. The local coverage ledger and frozen reads retain material for subsequent scrutiny. The [label evidence archive](label-evidence.tar.xz) preserves review decisions and the [aligned first copies](aligned-first-copies.jsonl.gz) show the independent observations, including disagreements. Each observation lists start and end in seconds within the anonymous WAV, character, measured Morse elements, confidence (A) or uncertainty (B), and word boundary after (A) or before (B).

In the working checkout, `recordings/benchmark-bundle/corpus.sqlite3` comes with the corresponding audio directory. To rebuild the portable database, run `python3 benchmarks/cw/benchmark.py export recordings/benchmark-bundle` from the project root. The normalized IQ files and local inventory are under `recordings/processed/`.

## Decoder replay after transcription

At revision `847d486`, the project decoder matched 3,794 of the 3,943 new passages exactly. It made 388 character edits over 27,819 normalized reference characters (1.39% CER). This measures performance on the accepted development passages. Weak or disputed material in the coverage ledger remains available for later review.
