# Search of unscored CW in the local source recordings

Two readers independently examined 135 anonymous candidate WAVs. Eighty-one trials contributed **98 scored field passages** from 12 original captures, totaling 234.656 s and 431 reference characters. The other 54 did not yield a publishable interval. The new passages copied at **86.31% character accuracy**, with 73 exact clips and 59 edits. On the enlarged 5,563-clip field catalog, the streaming decoder made **548 edits in 41,121 characters (98.67% accuracy)** and copied 5,309 clips exactly. The 516 paired synthetic derivatives have a separate catalog and score. [Per-clip references, predictions and measurements](scored.csv) · [Paired stress suite](../../synthetic/README.md)

| Measured on the scored WAV | Previous field clips | Added | Current field clips | New edits / characters | Current field character accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| SNR ≤5 dB in 250 Hz | 21 | 13 | 34 | 5 / 60 | 93.45% |
| Character speed ≤15 WPM | 90 | 22 | 112 | 6 / 69 | 95.99% |
| Character speed ≤10 WPM | 4 | 3 | 7 | 1 / 18 | 96.97% |
| Character speed >50 WPM | 3 | 5 | 8 | 5 / 57 | 90.91% |
| Element jitter >10% | 55 | 2 | 57 | 2 / 5 | 95.20% |
| Both ≤5 dB and >10% element jitter | 1 | 1 | 2 | 2 / 3 | 75.00% |

Rows overlap. The weakest verified excerpt keys `G O` at 1.7 dB, 12.9 WPM and 11.3% element jitter. Another keys `CQ DE AA7` at 3.8 dB and 9.6 WPM. At the fast extreme, a sender keys `TOMORROW TOO FOR NIC` at 60.0 WPM. Five new fast passages came from three trials. Eight additional passages have measured inter-letter jitter above 10%. Weak hand-sent passages with enough marks and gaps to establish irregularity remain scarce. [Weak and irregular G O](../../audio/rescan-pd10ea51c7-384.wav) · [Slow CQ](../../audio/rescan-pe4b7e5700-528.wav) · [Fast passage](../../audio/rescan-542cec5b0c-52752.wav)

## Reference review

The readers received the intended pitch and anonymous mono WAVs. Each independently inspected carrier phase, envelopes, mark timing and the surrounding spectrum. Publication required at least two consecutive complete, time-aligned characters with support for their internal gaps and word spaces. Cuts use a short margin in the adjacent gap. Source bounds and hashes permit reconstruction of every trial and every accepted cut. The strongest nearby station, a clipped edge and a plausible completion of a callsign could all give a different transcript. Uncertain portions remain in the review evidence.

For the fast 20 ms sender, a third blind envelope read had already been frozen. The first and third reads agreed on every dot and dash in three passages, with at most 11 ms between their mark-edge estimates. The second reader recovered shorter segments through the fades. The space boundaries were checked against that sender's extended letter spacing. Two slow readings with similar `4PMB/` groups occurred in different original captures at different times and frequencies. Both retain the same December split group. The streaming decoder was scored after the references were fixed. [Initial machine suggestions](first-passes.jsonl.gz) · [Blind inspections and uncertainties](blind-reads.jsonl.gz) · [Decisions, time-aligned marks and trims](decisions.jsonl.gz)

## Survey coverage

The initial December 6 pass searched the 24 original recordings present in the checkout against the 5,465-clip catalog at `4eba568`. Signed I/Q spectra were searched on both sides of zero. USB used positive frequencies, and receiver audio used 100–3,000 Hz. The original November 29 contest IQ files were unavailable. The candidate count includes interference, images, uncertain keying and partial characters. Only a reviewed passage with a verified reference belongs in a scored corpus.

| Originals | Files | Source duration | 12 s time windows | Spectral peaks tested | Candidate intervals | Existing excerpts masked |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gqrx | 12 | 15 min 41 s | 83 | 1,733 | 98 | 141 |
| HDSDR | 2 | 2 h 59 min 44 s | 899 | 18,627 | 1,957 | 1,280 |
| WebSDR | 10 | 27 min 53 s | 145 | 167 | 10 | 95 |
| Total | 24 | 3 h 43 min 18 s | 1,127 | 20,527 | 2,065 | 1,516 |

[Per-file coverage, passbands and source hashes](coverage.json) · [All 2,065 interval hypotheses](rf-candidates.jsonl.gz) · [99 RF trials, rendering parameters and waveform hashes](review-packs.jsonl.gz)

The detector compares each spectral line to a local median noise estimate on an approximately 8 Hz grid. Up to 32 peaks advance per time window. It isolates each line as a 500 Hz complex channel, takes a coherent average, and fits mark and gap lengths across roughly 5–75 WPM. Long gaps carry little weight in the element-speed fit. The search masks intervals already scored within 65 Hz of the line and keeps candidate cuts between apparent character boundaries. Spectral contrast, timing residual, a search SNR estimate and mark count are recorded without a transcript. A candidate can span multiple senders or a non-CW signal. The final corpus measurements use the released audio and reviewed marks.

The first RF pack contained 25 trials selected across low SNR, high timing residual, slow and fast regimes. A second pack contained 32 shorter trials. For the second pack, windows of up to 4.6 seconds were assessed at two coherent averaging widths (4 and 8.4 ms Gaussian standard deviation). Candidate marks had to appear at both widths. The ranking used agreement between the envelopes, mark-length fit, narrowband contrast, and phase stability within marks. Power in mark and gap interiors was remeasured after a 125 Hz low-pass on the complex baseband. All 32 had preliminary SNR below 8 dB and eight were at or below 5 dB. Rank scores, preliminary SNR values and speed estimates describe search evidence. Each selected trial was screened for coincident keying on previously scored RF channels. All search hypotheses are available for follow-up.

## Coherent weak-signal retry and WebSDR gaps

The `--weak` pass rescanned all 24 originals. The initial short coherent average resolves fast keying. On a marginal spectral line, the retry measures the complex envelope with several longer integration times and requires two fits to agree on the speed and time bounds. On a 17 WPM test signal with ±18% timing variation and 0 dB SNR in 250 Hz, the retry measured 17.18 WPM and −0.62 dB. The same test also checks clean 10 and 60 WPM senders. The weak pass returned 2,886 hypotheses, including 1,699 accepted by the longer-window path. Of these, 564 had a preliminary estimate at or below 5 dB. The first and weak surveys cover the same recordings and have overlapping results. [All weak-pass hypotheses](weak-candidates.jsonl.gz)

A third RF pack contained 18 previously unreviewed weak candidates with resolved carriers and sustained narrowband contrast. For the WebSDR originals we also examined unscored gaps of at least 0.94 s around the previously measured target pitch. Thirty-six gaps passed a modulation screen and were sent to both readers as original receiver PCM. Their proposed pitch, source sample bounds and hashes are preserved, including unsuccessful trials. [WebSDR gap inventory](web-gaps.json)

## Search for uneven sending

The fourth RF pack re-examined the 2,886 weak-search hypotheses after masking the original catalog and all 111 earlier trials. Of these, 2,599 had enough usable duration and marks for this search. Two Gaussian coherent averages (3.8 and 7.6 ms standard deviation) provided independent bandwidth checks on each short window. Each fit grouped the mark lengths into dots and dashes and measured short intra-character gaps. The jitter estimate pools absolute fractional deviations from each class's own median, matching the field estimator's minimum of three observations per class and eight pooled observations. This excludes a fixed dot/dash weighting bias from the jitter value. Class assignments are inferred during discovery and checked against the label when measuring a scored clip. The archived primary and weak surveys predate these jitter fields. Fresh surveys include the proxy and its support counts.

In total, 314 subwindows met the timing, phase, bandwidth agreement and neighbor-contrast criteria. The 24 submitted trials came from the two HDSDR files. Their preliminary narrowband jitter estimates ranged from 14.29% to 70.49%, and five were below 8 dB in the search SNR estimate. Fading or merged marks can inflate a preliminary value. The waveform hashes, support counts, both jitter estimates and ranking measurements are in the batch 4 entries of the review-pack archive. To repeat the selection with the original survey population, use a copy of the catalog at `4eba568`; passages adopted from these trials are masked by later catalog versions.

```sh
python -m benchmarks.cw.review.targeted-rescan.irregular recordings irregular-review --catalog original-corpus.json
```

## Collect candidates from another capture

Run from the repository root, supplying the original files. This PowerShell example writes each source's coverage JSON and candidate JSON Lines, plus an optional balanced blind pack and a separate identity map. Pass only the WAV directory and intended pitch (700 Hz) to a blind reader.

```powershell
$captures = (Get-ChildItem -Path recordings\* -File -Include *.wav,*.raw).FullName
python -m benchmarks.cw.find_candidates $captures --output candidate-survey --weak --pack-size 40
```

For a fresh survey of the same sources, the current catalog additionally masks passages accepted since this run. To replay the **specific historical review trials**, run the following command from the checkout. It verifies each original file hash, recreates the RF trials with a 320 Hz full-width Hamming FIR at 700 Hz, extracts the WebSDR trials from original receiver audio, and checks each trial hash and scored PCM trim. The destination must be new.

```sh
python -m benchmarks.cw.review.targeted-rescan.replay recordings reproduced-review --verify-scored
```
