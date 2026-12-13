# Search sensitivity across extreme speeds and two additional backgrounds

Run the [finder check](../../../../.agents/skills/find-cw/scripts/check_sensitivity.py) on training copies only. Use the same four passes and 0.95 burst threshold as the off-air survey. The check runs on the original background, then again with planted signals in memory. A hit is a candidate within 10 Hz. A free position has no matching candidate in the original. Injections can slightly alter which existing stations pass near the detection threshold. No reference transcriptions or recordings from the sensitivity study enter a training or test set.

Each run crosses 3, 6, 13, 32, 55, 78 and 96 WPM with six levels, six styles and two durations. These are the nominal starting speeds. The abrupt style changes by a factor of two in the same passage. There is also regular keying, manual dashes, swinging tempo, hesitation within and between letters and highly variable mark-to-gap ratios. Use 6 and 24 seconds inside 40 s windows, a random linear carrier drift up to 6 Hz across the transmission, slow fading and rounded edges. Nominal SNR uses the local median spectral density times 250 Hz before drift, fading and keying.

| Statistic | [Gqrx I/Q](legacy-sensitivity.json) | [Receiver noise](noise-sensitivity.json) |
|---|---:|---:|
| Baseline coincidences | 46 / 504 | 28 / 504 |
| First search only | 302 / 504 | 303 / 504 |
| All searches | 470 / 504 | 466 / 504 |
| Hits at free positions | 424 / 458 | 438 / 476 |
| −14 dB | 58 / 84 | 53 / 84 |
| −11 dB | 77 / 84 | 78 / 84 |
| −8 dB | 83 / 84 | 83 / 84 |
| −5, −2 and +4 dB | 252 / 252 | 252 / 252 |
| 3 WPM | 71 / 72 | 72 / 72 |
| 96 WPM | 64 / 72 | 63 / 72 |
| 24 seconds, −14 dB | 38 / 42 | 39 / 42 |
| 6 seconds, −14 dB | 20 / 42 | 14 / 42 |

Short, very faint stations remain the main search limitation. Finding the center alone cannot establish readability. This experiment has repeated backgrounds, tests waveform placements on old training receivers and estimates neither prevalence nor error bars for future independent sessions.

From the MorseDecode root, use fresh result filenames. The second command assumes CWformer is a sibling repository.

```sh
python .agents/skills/find-cw/scripts/check_sensitivity.py recordings/gqrx_20261123_000841_14033600-IQ-80k.wav benchmarks/cw/review/dec12/legacy-captures.json legacy-sensitivity.json --stations 12 --seed 276501
python .agents/skills/find-cw/scripts/check_sensitivity.py ../CWformer/recordings ../CWformer/benchmarks/field5/noise-captures.json noise-sensitivity.json --stations 4 --seed 276502
```
