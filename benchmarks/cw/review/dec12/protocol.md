# December 12 full-band survey and blind review

The search covers every HDSDR I/Q file in the recording folder, including short pre-runs and two files with an unfinished header. [Originals and time partitions](captures.json)

The 18 originals span 75,267.541 seconds at 48,000 complex samples/s. Earlier CWformer studies mention five by name. The 13 additional originals span 64,832.469 seconds. The 40.064 s pre-run at 00:27:20 UTC on December 7 had been inventoried but unused. Four others previously supplied a subset of receiver settings. No byte-identical original was found among accessible audio and I/Q files in the user's profile, D: or E:. The three HDSDR originals in the previous public benchmark are different. This inventory does not establish absence from inaccessible locations, compressed archives or other encodings.

Read signed little-endian I followed by Q. Take the WAV timestamp and center frequency from the auxiliary block. The RAW file uses its filename and the earlier 48 kHz assumption. Two rollover WAVs at 03:24:49 UTC on December 8 and 06:55:11 UTC on December 10 have both RIFF and data lengths zero. Their fmt and auxi chunks are present and the payload after byte 216 is divisible by four. Use all 120,174,592 and 73,651,200 complete frames, respectively, without modifying the source. Use elapsed samples for offsets. The auxiliary stop times are unreliable in the unfinished headers.

Keep the two December 5 recordings in development. For the two long previously studied December 6–7 originals, preserve the existing final-quarter validation regions and 60 s guard immediately before each. The remaining recordings are available for training. Set the split for the complete RF passband at a given source sample before extracting any channel, echo, noise, or timing donor. Protect the earlier test sets.

## Detection before interpretation

Search the full −24 to +24 kHz baseband, including the DC region and receiver skirts. Each 32 s tile retains up to 4 s of context on either side without crossing a partition. The 2,363 tiles have disjoint cores. These three passes use no decoder output or text.

1. Search 1, 4, and 16 Hz spectral grids with burst and sustained power statistics. Screen the local peaks using on/off contrast at three envelope bandwidths. Keep every peak and its measurements. Render plausible modulation through a 450 Hz receiver.
2. Use four-second overlapping coherent integrations and the entire window for faint stable lines. Send all extra lines through a 240 Hz receiver, including lines without a Morse duration fit.
3. Search both phases of the 2 and 16 Hz short-time spectral grids. Combine instantaneous power and tracks with different slopes over time. Admit short or intermittent events with no dit, word-gap or speed criteria. Also include every original first-pass spectral peak previously rejected by the keying screen unless a trial is already centered within about 9 Hz. Use a 184 Hz receiver. These extra trials can contain noise, digital modes and sidebands.

The complete-window FFT grid uses duration n seconds with padding. The signed tuning offset in Hz is k/n, followed by a zero-phase fifth-order Butterworth magnitude response and a 700 Hz audio oscillator. Each anonymous PCM is signed 16-bit mono at 8 kHz. The original frame corresponding to review frame j is bounds[0] + 6j. Hash the rate, sample width and PCM bytes in the review-cw convention. Keep the map away from both independent readers. Use the packed ID to join the survey and the original readings. The two readers see only mono WAVs, a target of 700 Hz and the review instructions. No regular clock or particular spelling is required for inclusion.

## Controls and decisions

Test detection by adding known Morse to copies of training I/Q. Measure nearby candidate centers with and without injection. A hit within 10 Hz measures search coverage. Transcription accuracy requires a separate check. Supplement regular and moderately jittered probes with weighted, hesitant, oscillating and highly erratic keying. Give the readers separate anonymized positive and negative examples. Keep all controls out of the off-air catalog and training.

Freeze both independent passes before matching. Require the identical dot/dash pattern on the intended carrier with agreeing character boundaries and constituent pulse edges. Use physical gap evidence or split around disputed spaces. Review off-frequency interference, very short coincidences, possible digital modulation, clock changes and duplicate sidebands. Publish only corroborated intervals. Keep unresolved observations in the review ledger. A rejected or blank region can still contain CW. Freeze the references before any production decoder measurements. The prior corpus and historical error budgets remain intact.
