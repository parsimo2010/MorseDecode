# December 12 full-band survey and blind review

The search covers every HDSDR I/Q file in the recording folder, including short pre-runs and two files with an unfinished header. [Originals and time partitions](captures.json)

The 18 originals span 75,267.541 seconds at 48,000 complex samples/s. Earlier CWformer studies mention five by name. The 13 additional originals span 64,832.469 seconds. The 40.064 s pre-run at 00:27:20 UTC on December 7 had been inventoried but unused. Four others previously supplied a subset of receiver settings. No byte-identical original was found among accessible audio and I/Q files in the user's profile, D: or E:. The three HDSDR originals in the previous public benchmark are different. This inventory does not establish absence from inaccessible locations, compressed archives or other encodings.

Read signed little-endian I followed by Q. Take the WAV timestamp and center frequency from the auxiliary block. The RAW file uses its filename and the earlier 48 kHz assumption. Two rollover WAVs at 03:24:49 UTC on December 8 and 06:55:11 UTC on December 10 have both RIFF and data lengths zero. Their fmt and auxi chunks are present and the payload after byte 216 is divisible by four. Use all 120,174,592 and 73,651,200 complete frames, respectively, without modifying the source. Use elapsed samples for offsets. The auxiliary stop times are unreliable in the unfinished headers.

Keep the two December 5 recordings in development. For the two long previously studied December 6–7 originals, preserve the existing final-quarter validation regions and 60 s guard immediately before each. The remaining recordings are available for training. Set the split for the complete RF passband at a given source sample before extracting any channel, echo, noise, or timing donor. Protect the earlier test sets.

## Detection before interpretation

Search the full −24 to +24 kHz baseband, including the DC region and receiver skirts. Each 32 s tile retains up to 4 s of context on either side without crossing a partition. The 2,363 tiles have disjoint cores. These four passes use no decoder output or text.

1. Search 1, 4, and 16 Hz spectral grids with burst and sustained power statistics. Screen the local peaks using on/off contrast at three envelope bandwidths. Keep every peak and its measurements. Render plausible modulation through a 450 Hz receiver.
2. Use four-second overlapping coherent integrations and the entire window for faint stable lines. Send all extra lines through a 240 Hz receiver, including lines without a Morse duration fit.
3. Search both phases of the 2 and 16 Hz short-time spectral grids. Combine instantaneous power and tracks with different slopes over time. Admit short or intermittent events with no dit, word-gap or speed criteria. Also include every original first-pass spectral peak previously rejected by the keying screen unless a trial is already centered within about 9 Hz. Use a 184 Hz receiver. These extra trials can contain noise, digital modes and sidebands.
4. Search a 1 Hz grid with overlapping one-second Tukey windows. Integrate the central and adjacent bins over 3 to 8 s to find short, drifting carriers. Select 0.95 on a development sweep from 0.65 to 1.20 and use a 168 Hz receiver. In the development injections, reducing this threshold to 0.85 would rescue seven additional signals, with 19 additional coincidences in the unmodified recordings.

The complete-window FFT grid uses duration n seconds with padding. The signed tuning offset in Hz is k/n, followed by a zero-phase fifth-order Butterworth magnitude response and a 700 Hz audio oscillator. Each anonymous PCM is signed 16-bit mono at 8 kHz. The original frame corresponding to review frame j is bounds[0] + 6j. Hash the rate, sample width and PCM bytes in the review-cw convention. Keep the map away from both independent readers. Use the packed ID to join the survey and the original readings. The two readers see only mono WAVs, a target of 700 Hz and the review instructions. No regular clock or particular spelling is required for inclusion.

## Controls and decisions

Test detection by adding known Morse to copies of training I/Q. Measure nearby candidate centers with and without injection. A hit within 10 Hz measures search coverage. Transcription accuracy requires a separate check. Supplement regular and moderately jittered probes with weighted, hesitant, oscillating and highly erratic keying. Give the readers separate anonymized positive and negative examples. Keep all controls out of the off-air catalog and training.

Freeze both independent passes before matching. Require the identical dot/dash pattern on the intended carrier with agreeing character boundaries and constituent pulse edges. Use physical gap evidence or split around disputed spaces. Review off-frequency interference, very short coincidences, possible digital modulation, clock changes and duplicate sidebands. Publish only corroborated intervals. Keep unresolved observations in the review ledger. A rejected or blank region can still contain CW. Freeze the references before any production decoder measurements. The prior corpus and historical error budgets remain intact.

## How many planted signals reach a review channel?

The same 672 locations were used for steady-frequency keying, drifting keying and unmodified I/Q. A separate 672 were used for irregular sending. All injection carriers are in copies of training captures. SNR refers to power while keyed against a locally estimated 250 Hz noise band, before fading. The detector sees whole-passband data. Count a hit within 10 Hz of the nominal injection center, irrespective of the shape of the keying or whether a reader can copy it. Coincidences with other transmissions are possible. The unmodified positions estimate that effect. These are development checks because burst thresholds were chosen here. The irregular set uses independent timing and noise locations.

| Condition | First pass | Through coherent | Through transient | All four | All four at −11 dB | All four at −8 dB |
|---|---:|---:|---:|---:|---:|---:|
| Steady frequency | 506/672 | 647/672 | 651/672 | 661/672 | 85/96 | 96/96 |
| Frequency drift | 496/672 | 606/672 | 627/672 | 665/672 | 89/96 | 96/96 |
| Irregular sending | 557/672 | 637/672 | 651/672 | 668/672 | 92/96 | 96/96 |
| Same locations without the first two injections | 14/672 | 31/672 | 39/672 | 48/672 | 6/96 | 10/96 |

Every missed signal was a short exposure at −11 dB. The irregular group includes bug-style (168/168), highly uneven (167/168), hesitation (167/168) and swinging (166/168) keying. See [counts by condition](detection-results.json) and [individual trials](detection-controls.jsonl.gz). The separate blind reading controls measure the cost of requiring two literal mark witnesses.

## Earlier recordings

The reusable [find-cw skill](../../../../.agents/skills/find-cw/SKILL.md) combines these searches and prepares a separate anonymous directory for [review-cw](../../../../.agents/skills/review-cw/SKILL.md). It rendered exactly the same PCM hashes on three initial source windows containing 437, 232 and 274 candidate channels. The earlier local archive contains [31 audio and RF files](legacy-captures.json) and [two 10 MHz I/Q files](wide-captures.json) spanning 20,689.122 s of source time. Survey both complex-frequency halves in full. Retain only one channel of duplicated stereo after confirming equality at every sample. Preserve the earlier Gqrx upconverter offsets and the nominal uncertainty. Resample using overlapping one-second sections with 100 ms guard on both sides and carry absolute phase across sections. Adjacent 48 kHz working bands have disjoint cores up to 44 kHz wide.

Assign all new readings of a previously used original to its prior CWformer split, including the historical 20 m test. Keep the established comparison manifest and all old clip identities unchanged. Suppress duplicate keyed spans on the same source clock. The one previously unrepresented 14.1226 MHz recording from November 23 uses the training split of that day.

The three [public source recordings](../../public-audio.md) were recovered from the documented downloads. All downloads, the four prepared WAVs and six earlier PCM excerpts matched the published hashes. Rescan the three independent prepared recordings as a separate [original holdout](public-captures.json), leaving the generated static variant out of the survey. The 30 tiles produced 5,794 distinct review WAVs. [Full public-source survey](public-survey.jsonl.gz) · [Coverage and hashes](public-coverage.json)

## HDSDR coverage

| Stage | New channel windows | Coverage and checksums | All spectral proposals and tuning records |
|---|---:|---|---|
| Modulation | 134,862 | [Counts](primary-coverage.json) | [Survey](primary-survey.jsonl.gz) |
| Coherent integration | 206,563 | [Counts](deep-coverage.json) | [Survey](deep-survey.jsonl.gz) |
| Intermittent signals | 118,523 | [Counts](transient-coverage.json) | [Survey](transient-survey.jsonl.gz) |
| Drifting bursts | 95,942 | [Counts](burst-coverage.json) | [Survey](burst-survey.jsonl.gz) |

All four passes independently covered 3,612,841,984 native complex frames in 2,363 disjoint time cores. The 555,890 channel windows span 6,145.13 h of audio summed over frequency and context. This includes simultaneous carriers, alternate views, empty channels, non-Morse transmissions, interference and aliases. Control trials are additional. Each ledger contains one JSON object per line, compressed with gzip. Use the recording SHA-256 and core bounds as a tile key. The measured pitch minus 700 Hz corrects the nominal k/n offset. A final fraction of a review sample is rounded down.

The [31 earlier local originals](legacy-coverage.json) yielded 222,542 channel windows across 1,188 tiles. Their [survey](legacy-survey.jsonl.gz) records 54,125 modulation, 69,629 integrated, 52,743 intermittent and 46,045 burst proposals.

## Blind first pass

Two fresh-context readers developed separate automated acoustic transcribers, each with anonymous WAVs alone. Their [frozen copies](primary-read-lock.json) preserve per-symbol Morse patterns and pulse boundaries along with abstentions. The coordinator checks waveform support and [matches the marks](consensus.py), splits at disputed boundaries, and keeps an audit of excluded attempts. No language completion or production decoder output enters these decisions. Review figures are spot checks. This is large-scale automated acoustic review with independent implementations, without a claim of human listening to each channel.

On [hidden trials mixed into the modulation pass](primary-read-audit.json), the first pair retained at least one group in 399 of 756 keyed windows and zero of 420 negative windows. Of 16,135 accepted symbols, 16,054 (99.50%) matched the key and every edge within 35 ms. The passes verified 30.82% of the 52,093 available symbols. Five internal spaces differed among 14,289 measured gaps. Of 1,806 groups, 1,730 were exact. This stringent initial result also exposes substantial undercoverage at low SNR. At −5 dB only five of 7,433 symbols passed, and none did at −8 dB. Finding a keyed carrier and verifying its literal text are separate tasks. These controlled trials estimate errors on known keying, and cannot establish error rates on off-air copy.

The separate [irregular injection challenge](transient-read-audit.json) included 672 signals with 17,200 symbols, short transmissions, sharp speed changes, deliberately ambiguous pauses and a live receiver background. The first pair recovered 191 verified injected symbols among 236 proposed, and 19 of 105 matched adjacent boundaries disagreed with the intended word spacing. Of those 19, 17 came from the hesitation simulation. The [unmodified-background replay](transient-background.json) found physical support for 17 of the proposed symbols with the injection removed, including all 14 proposed below 0 dB. Of those 17, 15 were in groups entirely outside the injected message. Count every disagreement in the conservative totals. Do not mistake existing traffic for verified copy of a weak simulated target.

## Review artifacts

Each archive in the [survey release](https://github.com/parsimo2010/MorseDecode/releases/tag/cw-survey-20261212) contains a per-window disposition and complete first reads including uncertainty. Compare each asset and its decompressed members against their SHA-256 indexes. The [reader source](readers-ab.json), [modulation](primary-evidence.json), [coherent](deep-evidence.json), [intermittent](transient-evidence.json), and [training noise](noise-evidence.json) archives are separate. Both first readers abstained on every one of the 2,996 receiver noise channels. A later raw PCM check also covers stations that received no proposed text. Reproduce that check with [verify_pcm.py](verify_pcm.py).

Previously accepted marks are frozen for [supplementary passes](supplement.py). Check all cross-reader pairs on the original waveform. Suppress labels on disputed keys, at unsupported crop edges and across uncertain sender spacing. A lone reading or two views from one reader cannot establish literal copy. [Resolution](resolve.py) logs sources of overlapping copy as well as sender-relative gaps near the midpoint between typical letter and word gaps. Preserve another [nearby carrier diagnostic](interference.py) for crowded channels. This measures the narrow peak 37–205 Hz away inside the receiver passband relative to the desired peak. A nearby peak must be at least 12 dB over the off-centre median, and within 16 dB of the target. The original 250 Hz SNR estimate includes interference. Neither statistic establishes another station's identity or modulation.

## Interference controls and screening

As a challenge, run both independently authored readers on a second view of the original controls. The second view retains one real component in a locally estimated carrier frame. Compare every group against the unchanged audio, including agreements between readers working from different views. Of [752 additional symbols proposed in keyed windows](phase-study.json), 700 matched a transmitted key. An additional 50 proposals were in eight frequency shift keying (FSK) negative windows. **Exclude this method from the benchmark.** The original first pair did not accept any negative control. Neither receiver enhancement nor agreement alone establishes readable CW.

[Screen](screen.py) all accepted PCM against the timings, Morse patterns, duplicate hashes, evidence ledger and proposed alternating carrier. This last check measures power in target marks and gaps at separations of 60 to 244 Hz. It is a diagnostic. On [control groups](alternate-study.json) it flagged four of 18 false FSK groups from the rejected approach and four of 1,806 original keyed groups. Short opposing tone patterns can also occur with simultaneous stations.

For the 31 flagged HDSDR clips, inspect the surrounding uncut audio. Compare envelope fluctuations over 3.2 s at the estimated carrier and the flagged offset, removing slow fading. The most negative [local cosine similarity](accepted/hdsdr-complement.json) was −0.3661. For comparison, all eight affected 170 Hz FSK controls measured below −0.99 [at the known frequencies](complement-controls.json). The short clips include independent keying, gaps and overlapping marks. Keep these 31 with flags. This check cannot exclude every other digital mode, weak alternation or interference outside the selected passband.

## HDSDR reference extension

The [selection ledger summary](accepted/hdsdr-selection.json) and [extraction lock](accepted/hdsdr-lock.json) bind 80,880 clips and 419,261 non-space symbols. The split comprises 77,845 training, 2,897 validation and 138 guard clips. Whole-file and earlier-training exclusions may further reduce the training count. The [screen report](accepted/hdsdr-screen.json) and [complete decisions](accepted/hdsdr-decisions.json) preserve conditional measurements and omitted keys. The [burst](burst-evidence.json) and [earlier public recordings](public-evidence.json) also have independent first-pass archives.

Use [the expanded index](../../expanded.json) with the benchmark reader. The original catalog remains fixed for repeatable comparisons. Clip IDs join the per-clip timing ledger in the accepted directory. Its mark times are relative to the clip. Names of channels and their receiver start, tuning, source hash and search window appear in the compressed catalog. Report partial copy as partial. Gaps outside an approved clip and windows with abstentions have no reference text. The reference is an instrument-assisted consensus of independent signal-only readers, without a language model or production predictions. These are automated readings, with targeted visual checks. They do not have independent human confirmation.

## Additional copy in historical receivers

The [legacy decisions](legacy-evidence.json) cover 222,542 windows across 31 local originals, including 54,125 modulation proposals and 168,417 additional windows. Two readers supported 140,862 physical symbols before removing overlaps. The three earlier public sources yielded another 124 proposals with two witnesses. Apply [the same overlap checks](accepted/historical-selection.json) to all of them. Exclude intervals from the original 7,740 clips, repeated windows, image responses and isolated or disputed keys.

The [result](accepted/historical-lock.json) contains 19,303 additional clips with 77,195 keyed symbols. Of these 18,390 came from the modulation search, 874 from coherent integration, 32 from intermittent candidates and seven from the final burst search. The [screen](accepted/historical-screen.json) found 5,101 at or below 5 dB and 192 with uneven elements. The ten alternating-carrier flags showed no persistent opposition in [longer windows](accepted/historical-complement.json). Retain 17,328 in training regions, 1,367 in validation, 592 in the historical test and 16 in the public holdout. No earlier denominator changes.

## Reconstructing the recordings

Obtain [audio packs and decision archives](https://github.com/parsimo2010/MorseDecode/releases/tag/cw-survey-20261212). Use `python -m benchmarks.cw.fetch_audio` to install the additional redistributable WAVs. The original, smaller benchmark keeps its original installation and catalog. Use `--offline --cache DIRECTORY` if the release assets are already local. The archive manifests include compressed size, SHA-256 and the expected number of clips. The installer verifies individual signed PCM after decompression.

For [previously hosted recordings](external-captures.json), use the original provider downloads and the [CWformer preparation script](https://github.com/parsimo2010/CWformer/blob/master/benchmarks/field5/archives.py) with `--out PCM_DIRECTORY`. The [local reconstruction tool](restore.py) uses the same overlap, sample grid, bin, filter and gain calculation as find-cw. From the MorseDecode root run `python -m benchmarks.cw.review.dec12.restore external PCM_DIRECTORY --cache CHANNELIZER_DIRECTORY`. Each original, complete anonymous render and individual clip must match SHA-256. Keep the provider recordings local.

### Rediscovery of historical keying

Run `python -m benchmarks.cw.review.dec12.rediscovery SURVEY_ROOT legacy public --bundle recordings/benchmark-bundle` after locking the search. Match the exact original SHA and compare its clock against the union of every actual anonymous channel's bounds within 10 Hz of the measured carrier. A partial intersection is insufficient. For IQ add the measured audio pitch minus the receiver pitch to the tuning offset. Include an 18 Hz sensitivity analysis. The groups use recorded measurements, with slow at or below 10 WPM, fast above 40, weak at or below 5 dB in 250 Hz, and irregular above 10% element jitter. The groups can overlap.

Of the [6,343 local references with pitch](legacy-rediscovery.json), 6,302 have full 10 Hz coverage in the first search. Extending with the coherent pass raises that to 6,342. The intermittent pass covers the remaining one. Together the channels cover all 299 weak, 147 irregular, 26 slow and 49 fast measured references. All four [measured public examples](public-rediscovery.json) are also covered. The 14 unresolved local and one unresolved public references have separate pitch estimates. These use the strongest changing peak of a 150 ms Hann spectrum of the original verified clip, accepting it only within 10 Hz of the strongest time-average peak. All 15 match fully. This weaker evidence can be affected by another sender. Exclude the static-added duplicate public clip.

This measures recovery of known carriers and their time ranges on previously found CW. It cannot establish completeness on signals missed by the earlier search, separate close co-channel callers, or show that any particular symbol has an independent reading. The injected signals and blinded negative controls test those limits separately.

### Correction for mistuned historical views

The first historical selection at `0cbcfc2` used the receiver's nominal tuning when the measured pitch differed from its oscillator by 18 Hz or more. A separate measured-pitch check found 212 overlapping new symbols across 34 prior clips. The corrected selection uses the measured carrier for every available pitch. Repeat all decisions with the same frozen readings and deduplication order. After removing overlaps and retaining newly eligible passages the net change is 29 fewer clips and 204 fewer symbols. This revision replaces the earlier historical part before using it for CWformer training. The previously reserved test denominators remain fixed.

[Audit of all selected marks](accepted/overlap-audit.json) · [Training-background sensitivity, including 3 and 96 WPM](extreme-checks.md). The independent audit checks against the source-clock catalog before inserting each additional group. Require no overlapping keys within 18 Hz, suppress unknown-pitch prior intervals, and compare image patterns separately.

### Per-source counts

The [recording summary](recording-summary.csv) includes filenames, original SHA-256, seconds, proposals by pass, approved clips, non-space keyed symbols, split and measurement counts. The 13 additional HDSDR originals are marked `new`. The previously inventoried short file is `unused pre-run`. The four earlier partial searches are marked separately. Each candidate is a tuned time window. Several can cover the same transmission. Summed channel durations include simultaneous stations. Counts by signal strength, speed, and element variation overlap. The measurement columns identify their denominators. Only the time and frequency ranges of agreed copy have reference text. The three training receiver backgrounds have proposals with no verified copy.

## Subsequent audits

Use the [additional independent readers, simulations and direct blind spot checks](corroboration.md) to interpret the results above. The first HDSDR and historical ledgers remain available. The scored catalog now omits the 14 uncertain and disputed clips flagged in the additional spot check. The recorded totals in the earlier sections describe the initial paired pass. The per-source table uses the current approved copy.

The [complete two-receiver 10 MHz search](wide-coverage.json) spans 4,560 disjoint time and frequency regions and 928,496 anonymous channels. The [rediscovery audit](wide-rediscovery.json) witnessed every one of the 1,376 earlier passages within 10 Hz over its entire time span. The primary pass alone covered 1,373 completely within 10 Hz. Coherent integration covered all three remaining gaps. This does not prove every faint new transmission was found.

The [additional corroboration pass](corroboration.md#short-and-intermittent-additions) yielded 3,637 new scored clips after the second direct blind audit. At this stage the combined catalog contained 111,546 clips, comprising the original 7,740 and 103,806 additions with 505,137 extra keyed symbols. Of the additions, 70,613 came from the 13 new recordings. The [per-recording counts](recording-summary.csv) are updated as additional surveys finish.

### Earlier CWformer events

The [41-event search](external-coverage.json) covers all 3,697 time and frequency cells in the [decoded source registry](external-captures.json), including both ears where different. This yielded 233,881 primary, 377,392 deep, 340,944 intermittent and 78,411 burst views. All 1,030,628 views have distinct PCM. The [survey manifest](external-survey-parts.json) binds the exact compressed file in two binary pieces. To reconstruct it with size and SHA-256 verification from the repository root, run `python -m benchmarks.cw.review.dec12.survey_parts combine WORK/external`. The release omits externally hosted source audio. Retain the original source assignments when reconstructing and never include prior evaluation days in training.
