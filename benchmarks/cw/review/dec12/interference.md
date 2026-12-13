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
