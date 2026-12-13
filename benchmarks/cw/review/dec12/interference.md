# Checking for other modulation

This is an acoustic follow-up to the [blind review](protocol.md). A narrow carrier can appear keyed when another mode moves energy between two or more tones. A neighboring sender can also transmit during the observed gaps. Measure both overlap during apparent marks and energy in the apparent gaps. Inspect the wider carrier over the full window before deciding. Preserve the original catalogs. No production decoder, recognition errors, spellings or earlier scores enter this review.

## Hosted recordings

The [first screen](accepted/external-screen.json) highlighted 335 of 92,554 provisional intervals. The [complement check](accepted/external-complement.json) measures anticorrelation in short windows on adjacent tones. The [independent power check](accepted/external-modulation.json) measures the proportion of down and up frames with a simultaneous off-frequency peak, using the local estimated unit to set time resolution. It had sufficient contrast on 92,553 clips. Its two triggers also occur among the manual exclusions below. These diagnostics select material for inspection. They cannot certify a negative result.

Examined all nineteen proposals below 6 WPM, including the ten in the 2017-08-21 reception of KC2LRC. In these ten, a staircase of carriers throughout the apparent gaps looks like slow on-off transmission when viewed at one frequency. Other slow candidates have a distinct 700 Hz line with intervening quiet and remain in the corpus. Three further training candidates have a second tone about 112 Hz higher and exceptionally strong anticorrelation in the overlap analysis. These could include real Morse, but there is no reliable way to isolate it. The [thirteen withheld cases](accepted/external-interference.json) carry their original PCM hashes, text, split and reasons.

Separately, [two direct readers](spot11/audit.json) inspected the [training draw](spot11/draw.json) without source information. Both endorsed the exact existing candidate on 77 of 96 clips. Withhold the 13 differences and six tentative agreements. One difference is entirely the representation of the same double dash. Keep the original exact-string rule even there. This deliberately difficult sample does not estimate a population error rate. The [cumulative exclusions](spot11/withhold.json) hold these disputes and the acoustic exclusions apart from the 97 earlier cases. No held-out transcript was revised based on model output.

Reproduce the additional signal check from the repository root using the pre-exclusion catalog, evidence and audio directory for the named group.

```sh
python -m benchmarks.cw.review.dec12.modulation_audit EXTERNAL_CLIPS --out benchmarks/cw/review/dec12/accepted/external-modulation.json
python -m benchmarks.cw.review.dec12.modulation_decisions
python -m benchmarks.cw.review.dec12.direct_review external EXTERNAL_CLIPS spot11 --subset benchmarks/cw/review/dec12/spot11/draw.json --after spot10
```

The provider files and extracts remain at their original source or on the local workstation. The index includes their cryptographic digests, source bounds and tone settings for verified [reconstruction](restore.py).

## Rapid tone changes

A direct [timing review](spot13/audit.json) found two apparent 120 WPM passages with alternate carriers. The original 31 ms FFT can blur three 10 ms transitions into one. Rechecked all 210,606 pre-exclusion survey clips through this round with a separate [8.5, 13 or 20 ms aperture](fast_alternation.py) chosen using the shorter observed durations. The test compares the center of each keyed interval with the center of each internal gap. It uses measured physical pulse times and pitch. It receives neither transcripts nor CWformer outputs.

* [First check](alternation-check.json) — all 210,606 clips had at least three marks. A possible opposite carrier occurred on 4,203, of which 1,141 met the stronger 85% occupancy condition. All 4,203 were followed up, including the less confident ones.
* [Neighboring signal](alternation-check-context.json) — examine the real pre-crop channel on both sides and on the original marking interval. Filter at both measured tones using two short averages of one beat period each. Subtract a 181 ms moving average and check whether changes are opposed over several time scales. The [context screen](alternation_context.py) selected 25 passages for detailed inspection.
* [Individual measurements](alternation-detail.json) — on the original interval and up to two seconds on either side, compare simultaneous and missing carriers. The [edge check](alternation_detail.py) counts how often a large target change coincides with a large opposite change. Nearby samples are correlated. This fraction describes the waveform, with no sampling uncertainty interpretation.

Six of these 25 were already withheld. The two 10 ms examples had opposite transitions on 94.81% and 92.58% of the sampled large changes, and the crop had essentially no silence on both frequencies together. The other four withheld examples had 68.06% to 98.18% opposed changes. Among the other 19 examples, 18 had at most 27.61%. One short four-mark training clip reached 49.11%, with both carriers simultaneously audible on about 11% of the crop and neither audible on about 17%. It lacked the sustained opposing changes of the confirmed examples. No additional exclusion was supported by this check. Other modulation is still possible, especially if the second carrier falls outside the receiver filter. These examples informed development of the check and cannot provide an independent sensitivity estimate.

To reproduce, start after restoring all extension WAVs through the timing review including the hosted sources. Use the two working directories holding the uncropped anonymous channels. The paths below are relative to the MorseDecode root.

```sh
R=benchmarks/cw/review/dec12
python -m benchmarks.cw.review.dec12.fast_alternation benchmarks/cw --parts hdsdr-timing hdsdr-faint external historical-extra hdsdr-burst wide-sweeps wide hdsdr-deep historical-sweeps hdsdr-sweeps hdsdr-extra historical hdsdr --out "$R/alternation-check.json"
python -m benchmarks.cw.review.dec12.alternation_context ARCHIVE_WORK "$R/alternation-check.json" --active HDSDR_WORK --out "$R/alternation-check-context.json"
python -m benchmarks.cw.review.dec12.alternation_detail ARCHIVE_WORK --active HDSDR_WORK
```
