# Pulsed interference in the November 29 IQ captures

The recordings contain at least two distinct rhythms. Power measured across widely separated frequency bins rises and falls around **6.8 times per second** in several LibreSDR captures. A separate **120 Hz** modulation appears with both radios. The slower rhythm is a good match for an audible “chug.” Without a timestamped example of what the operator heard, that identification remains provisional. [Measured envelopes and modulation spectra](chugging.png)

| Capture start (UTC) | SDR input | Common level swing (dB) | Median correlation across frequency slices | Prominent rhythms (Hz) |
|---|---|---:|---:|---|
| 14:45:44 | RTL 125 kS/s | 5.2 | 0.29 | 120, 42 |
| 14:50:19 | RTL 125 kS/s | 4.8 | 0.20 | 120, 240 |
| 17:04:36 | RTL 125 kS/s | 5.1 | 0.23 | 120, often 42 |
| 17:36:39 | Libre 10 MS/s | 5.2 | 0.85 | 120, 6.8 |
| 17:42:13 | Libre 10 MS/s | 3.7 | 0.60 | 120, 6.8 |
| 17:51:46 | Libre 625 kS/s | 5.5 | 0.69 | 6.8, 13.5, 120 |
| 18:00:53 | Libre 625 kS/s | 6.5 | 0.82 | 120, 240, 42 |
| 18:06:48 | Libre 625 kS/s | 5.6 | 0.63 | 60, 6.8, 13.5 |

Four six-second windows at 5%, 30%, 55% and 80% of each original capture were analyzed. In each millisecond, the median spectral power was measured in each of eight frequency slices. The common swing is the 95th minus 5th percentile of their median level in dB after subtracting each slice's baseline. The correlation column summarizes the 28 pairwise correlations. Values in the table are medians across windows. The two radios cover different spans at different times, so the correlation values cannot serve as a controlled comparison of receiver quality. Reproduce the window measurements with `python3 noise.py PATH_TO_RAW_DIRECTORY`.

**The chug is frequency-selective.** Between 25 and 55 seconds in the 17:36:39 capture, the 7.220760 and 10.109666 MHz features pulse together at 6.8 Hz. Their 5–9 Hz amplitude envelopes have a correlation of **0.989** even though the carriers are 2.89 MHz apart. A comparison feature near 14.071447 MHz has only 0.036 correlation with the 7 MHz feature. These frequencies use the nominal converter offset. Over the same interval, power near nominal 10.109666 MHz tracks its nearby noise floor at 5–9 Hz with a correlation of 0.99. Near 14.998495 MHz that correlation is only 0.28. The slow modulation appears at both 10 MS/s and 625 kS/s, a sixteenfold change in recorded sample rate. These observations favor a pulsing interference source in the received spectrum or receiver chain. Some narrow features key roughly 68 times in ten seconds and can look like Morse on a waterfall. Real signals also have measurable, independently copied sequences of unequal mark and gap lengths through the disturbance.

**The electrical source remains unidentified.** A strong 120 Hz component is consistent with equipment powered from 60 Hz mains. It does not establish that the 6.8 Hz component comes from the same appliance. A full scan of all eight files found zero nonfinite samples, zero exact-zero samples, zero runs of 16 identical consecutive samples, and zero identical adjacent aligned blocks at sizes of 64, 256, 512, 1024, 2048 and 4096 complex samples. The raw files have no UHD transport timestamps or overflow counters. Lost samples can be concatenated with subsequent good samples and leave no zeros. A sample-content test alone cannot exclude short receive overruns.

## A short isolation test

At a frequency with strong 6.8 Hz pulsing, disable hardware AGC and hold RF frequency, gain, analog bandwidth and recording rate fixed. Save 15 seconds with the antenna connected and another 15 seconds with a 50-ohm termination on the Ham It Up antenna input. If the pulsing falls with the termination, investigate interference picked up by the antenna or feed line. If it persists, move the termination to the LibreSDR input. Disappearance at this step implicates the upconverter section, its power, or the connecting cable. Persistence points toward the SDR, its power or host coupling. For a suspected local source, repeat the same capture while switching individual nearby loads off and on. Capture Gqrx terminal output alongside the file to correlate UHD overflow reports with specific runs. [UHD receive overflow notes](https://files.ettus.com/manual_archive/release_003_007_000/manual/html/general.html)
