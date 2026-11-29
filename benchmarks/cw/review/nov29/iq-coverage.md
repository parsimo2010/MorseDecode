# November 29 amateur-band IQ inventory

Eight raw files produced twelve continuous, normalized complex-IQ slices. Frequency limits assume a 125.005 MHz converter oscillator with ±5 kHz uncertainty. Each basename below has a .sigmf-data file, a .sigmf-meta file and a source-provenance JSON file. Duration is source elapsed seconds.

| UTC | Band | MHz retained | Seconds | IQ kS/s | Occupied 10s cells | Strong timing | Primer WAVs | Extended WAVs | Short bursts | Common-mode flag | 6.8 Hz flag |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 14:45:44 | 20m | 14.000000–14.110180 | 253.0 | 125 | 692 | 149 | 56 | 60 | 67 | 0 | 1 |
| 14:50:19 | 40m | 7.000000–7.113120 | 374.0 | 125 | 1,632 | 161 | 120 | 168 | 132 | 1 | 0 |
| 17:04:36 | 20m | 14.000000–14.110160 | 686.9 | 125 | 4,758 | 1,185 | 485 | 580 | 726 | 4 | 2 |
| 17:36:39 | 20m | 14.000000–14.350000 | 310.1 | 400 | 1,936 | 407 | 157 | 210 | 241 | 0 | 1 |
| 17:36:39 | 30m | 10.100000–10.150000 | 310.1 | 62.5 | 148 | 0 | 2 | 7 | 0 | 1 | 1 |
| 17:36:39 | 40m | 7.000000–7.300000 | 310.1 | 400 | 223 | 3 | 5 | 15 | 5 | 0 | 1 |
| 17:42:13 | 15m | 21.000000–21.450000 | 303.9 | 500 | 22,037 | 402 | 164 | 2,999 | 461 | 6 | 11 |
| 17:42:13 | 17m | 18.068000–18.168000 | 303.9 | 125 | 3,564 | 0 | 0 | 576 | 11 | 0 | 0 |
| 17:42:13 | 20m | 14.000000–14.350000 | 303.9 | 400 | 4,881 | 558 | 241 | 638 | 823 | 1 | 4 |
| 17:51:46 | 15m | 21.000000–21.450000 | 307.8 | 500 | 1,217 | 254 | 105 | 135 | 176 | 0 | 5 |
| 18:00:53 | 20m | 14.000000–14.350000 | 304.6 | 400 | 1,930 | 405 | 160 | 221 | 268 | 0 | 1 |
| 18:06:48 | 15m | 21.000000–21.450000 | 366.2 | 500 | 1,604 | 329 | 119 | 155 | 188 | 0 | 1 |

The 10-second search and a second 2.5-second sweep cover all retained time and spectrum. The first stage keeps spectral peaks with key-like modulation; the timing pass checks mark/gap durations without assigning any character. Strong timing means a fit of at least 0.85 and at least 7 dB envelope contrast. A fit can also occur on an interferer or another digital mode. Extended WAVs span adjacent supported cells. Short bursts are independent extractions in the remaining time/frequency spaces. Candidate WAV totals count overlapping carriers and are not counts of verified benchmark clips.

For each excerpt the local RF control samples the median power in bins between about 250 and 1500 Hz on either side. The common-mode flag requires a target-vs-control log-envelope correlation of at least 0.70 and at least 6 dB change between the 10th and 90th percentiles of the control. The separate cadence flag marks excerpts with at least 40% of envelope modulation power near 6.8 Hz and its next three harmonics. Both are review cues. A pulsing interferer can be limited to one frequency, and a real sender or a repeated string of Morse dits can have a similar cadence. The time-resolved evidence and agreement of the blind readers determine which passages become reference labels.

All 12 slices passed exact sample-count and peak checks. The largest normalized complex error in the independently measured 10 ms carrier cells was -55.47 dB relative to the original, using a separate direct measurement on the raw source. Each band output has a fixed gain for the full file.

The companion [IQ preparation archive](iq-preparation.tar.gz) contains the SciPy scripts, per-slice SHA-256 and timing provenance, the search inventories, both renderer recipes and gain factors, blind-ID mappings, per-WAV SHA-256 values and QA reports. To reproduce the archive, place the original Gqrx files under `recordings/`, unpack the companion archive into a separate reference directory, and copy its Python scripts into a new, empty `recordings/processed/`. Follow the archived README from that new directory and compare its outputs to the reference checksums. The maps include unverified candidates for future listening audits. Benchmark reference labels are maintained separately in the corpus.
