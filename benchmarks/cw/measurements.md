# CW clip measurements and operating activity

The 5,563 scored field clips have 3,169 parent recording or channel-render entries. Measurements use the released mono WAV and reviewed transcript. The same metadata is available in the catalog and portable SQLite database. All 5,563 field clips were processed, including short callsigns, handoffs and masked passages. The catalog omits unsupported values and SQLite returns NULL for them.

| Field | What it measures |
| --- | --- |
| `tone_hz` | Audio pitch of the strongest Welch spectral line near the reviewed or nominal carrier. The search spans 350–1,200 Hz when a pitch hint is unavailable. The analysis grid is about 2 Hz for these 8 kHz WAVs. |
| `snr_250hz_db` | Typical keyed signal power divided by key-up background power in a 250 Hz band centered on the target. The background can contain receiver noise, QRN and other transmitters in that band. Receiver filtering, AGC and the local noise floor affect comparisons. |
| `mark_level_span_db` | 90th minus 10th percentile of mark-interior power in dB, with at least eight usable marks. Wide spans can come from fading, interference or changes in sending level. |
| `dit_ms`, `character_wpm` | Element clock and character speed. Speed is 1,200 divided by the clock in milliseconds. The clock is the median interval from a mark onset to the next onset within a character, divided by two units for a dit plus its gap or four for a dah plus its gap. With fewer than three cycles, the estimator uses the median normalized mark duration. Speed requires three aligned marks. |
| `dit_mark_ms`, `dah_mark_ms`, `element_gap_ms`, `dah_dit_ratio` | Median physical durations of dits, dahs and gaps inside characters. Compare them with the element clock to distinguish key-down weighting from overall speed. The dah-to-dit ratio requires two of each mark. |
| `element_jitter_pct` | Timing regularity within a clip. Each dit, dah and intra-character gap is compared with the median of its own class. The value is 100 times the median absolute fractional deviation pooled over classes with at least three observations. At least eight pooled observations are required. Smaller values indicate more repeatable timing. |
| `letter_gap_ms`, `word_gap_ms`, `letter_jitter_pct`, `word_jitter_pct` | Median observed gap between adjacent reviewed letters within a word and between adjacent words. Each jitter value uses the median absolute fractional deviation within that gap class and requires three observations. |
| `letter_spacing_ratio`, `word_spacing_ratio` | Median letter gap divided by three dit units and median word gap divided by seven dit units, respectively. Each requires two observed gaps of its type. A single-word clip can supply the letter ratio. |
| `farnsworth_ratio`, `effective_wpm` | Observed spacing stretch and equivalent PARIS speed. For median letter gap L, word gap W and dit unit T, the ratio is (4L + W)/(19T). Standard spacing gives 1.0 and double spacing gives 2.0. PARIS contains 31 internal units plus four letter gaps and one word gap, giving effective WPM of 60,000/(31T + 4L + W) with durations in milliseconds. The combined estimate requires three letter gaps and two word gaps. Slow hand spacing can also yield a high ratio. |
| `expected_marks`, `measured_marks`, `dit_marks`, `dah_marks`, `element_gaps`, `letter_gaps`, `word_gaps` | Sample sizes underlying the estimates. Compare measured with expected marks when selecting clips for analysis. `method` versions the estimator and `alignment` identifies the timing evidence. |

## Acoustic evidence and support

The analyzer verifies each clip's PCM hash and maps the literal reference, including prosigns, to Morse elements. It uses frozen reviewer mark boundaries where available. For other clips it measures key-down edges in the reviewed character windows or seeks a matching mark sequence in the whole clip. In partial windows, only consecutive measured characters contribute inter-character gaps. An unresolved alignment records zero measured marks. Timing uses a 1 ms grid. Very small reported jitter can reflect the grid resolution. Receiver filtering can bias physical edges, particularly for fast senders. A clip containing a handoff may characterize only the matched portion of the dominant carrier.

For SNR, the analyzer translates the target to baseband and retains frequencies within 125 Hz on either side. It averages power in the interior of each measured mark and intervening gap, trimming one quarter of the duration or 5 ms at each edge, whichever is larger. It requires three usable marks, three usable gaps and at least 6 ms per interior. With median key-down power H and median key-up power N, the estimate is 10 log10((H − N)/N) when H exceeds a positive N. This gives an audio SNR with a specified measurement bandwidth. A strong interferer outside that bandwidth can still affect a wideband decoder. Use the separate reception tags and filter provenance when selecting such clips.

Run `python benchmarks/cw/measure.py` from the checkout to reproduce the acoustic fields from the public WAVs and review archives with NumPy and SciPy. Keep reviewed source estimates available for comparison, including December's earlier WPM values in `recordings.channel_json`. The standard-library benchmark runner and exporter read the resulting catalog directly. The blind input list contains just clip IDs and WAV paths.

## Operating activity

Recording context describes the capture. A November 29 render inherits the documented contest-session context even when its excerpt consists of an unidentified callsign. Mixed wideband recordings can carry a POTA activation, a contest and a conversation on different frequencies. The two W1AW news recordings carry the bulletin label throughout, including the passage announcing a contest. The source notes also distinguish straight-key practice, a paddle demonstration, and off-air conversation.

Each clip has a type, basis and evidence pointer. Types include `contest`, `ragchew`, `bulletin`, `practice`, `pota`, `club-calling`, `general-calling` and `unknown`. Evidence is a repository-relative source document, a clip ID or the original capture name for insufficient context. The SQLite columns are `clips.activity`, `activity_basis` and `activity_evidence`.

| Basis | Evidence used |
| --- | --- |
| `source-notes` | The recording notes identify the activity. |
| `transcript` | The reviewed passage contains identifying content, such as a POTA call, a contest call or exchange in the documented contest session, or discussion of equipment or weather. General calling identifies an audible CQ when the operating event is unclear. |
| `identified-station` | A corroborating clip identifies the same station in the relevant session. |
| `nearby-on-carrier` | An identifying excerpt in the same capture lies within 35 Hz and 90 seconds. Qualifying anchors agree on activity. The stored evidence points to one of them. A frequency can change hands, so this is an inference. |
| `insufficient-context` | The evidence establishes too little about the operating activity. The capture context remains available separately. |

To compare decoding on contest clips with similar speed and SNR, select the population before joining decoder predictions.

```sql
SELECT c.id, c.text, m.character_wpm, m.snr_250hz_db,
       m.element_jitter_pct, m.farnsworth_ratio, c.activity_basis
FROM clips AS c
JOIN clip_measurements AS m ON m.clip_id = c.id
WHERE c.activity = 'contest'
  AND m.character_wpm BETWEEN 25 AND 35
  AND m.snr_250hz_db BETWEEN 10 AND 20
  AND m.measured_marks = m.expected_marks;
```

For November contest-wide comparisons, select by `recordings.activity_context = 'contest-session'`. For per-transmission comparisons, select by clip activity and basis. Report the number of non-NULL observations for each acoustic metric. Short excerpts contribute disproportionately few word-spacing measurements.
