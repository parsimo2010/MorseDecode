# Weak sending and slow integration

See the [design](integrated-study.md), [calibration and selected rule](integrated-development.json), [frozen methods](integrated-methods.json), [source package and anonymous copies](readers-mn.json), and [complete fresh test](integrated-check.json). The coordinator rebuilt both methods and reproduced both entire challenge ledgers byte for byte before scoring. The calibration used 8,154 windows. Thresholds were committed at `43bbe3a` before evaluating the reserved challenge.

Both readers recovered runs of weak letters in their own steady-clock, white-noise experiments. Those simulations use different conditions and acceptance criteria from one another and the [shared challenge](reader_controls.py). The latter includes drift, fades, occasional phase resets and interference, six types of timing and much faster keying. It scores every keyed character including digits. A jointly proposed symbol can still have the wrong extent or an unsupported pulse. Applying the extra confidence tests sharply limits what becomes reference text.

| Challenge | Sent | Correct shared attempts | Verified before veto | Verified after veto |
| --- | ---: | ---: | ---: | ---: |
| All | 138,871 | 8,144 | 3,728 | 589 |
| −8 dB | 19,859 | 27 | 1 | 0 |
| −5 dB | 19,819 | 184 | 36 | 0 |
| 5 WPM | 2,050 | 151 | 124 | 18 |
| 9 WPM | 3,720 | 342 | 268 | 106 |
| Bug | 19,799 | 720 | 350 | 0 |
| Erratic | 19,964 | 384 | 97 | 0 |

Of the 589 retained characters in 160 groups, all matched in spelling and timing. All 429 intervening gaps agreed, no inner symbol was skipped, and no negative triggered among 450 controls. These observations met the registered test. They cover 42 of 2,268 positive windows. At −5 dB the provisional groups included one extra incorrect extent among 37 proposed characters and at −8 dB one wrong character among two. The conservative rule retained no symbols at negative nominal SNR on this challenge. Apply this pair to the full local archive as additional witnesses. Keep the preceding independent methods and their decisions intact. Never equate a detection with readable Morse or score an abstention as a completed transcription.
