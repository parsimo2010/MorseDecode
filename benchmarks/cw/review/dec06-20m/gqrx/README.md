# Gqrx raw recording rescan

The scan covered 52 min of original IQ across nine captures and 13
capture/band combinations. A 10 s spectrogram window advanced in 5 s
steps. The search ranked peaks by the larger of long and short
integrations against their local spectral background. Complex channel
envelopes supplied mark shape and timing evidence at several integration
widths. A separate short-burst fit kept groups too short for the
ordinary timing gate. The survey masked prior passages by source
SHA-256, time bounds and RF offset. [Coverage and counts](coverage.json)

Two readers froze their copies of 447 anonymous mono trials with the
intended pitch. They compared received mark edges, element types and
intervening gaps. Independent narrowband plots resolved disputed marks
and showed that several apparent high-speed patterns came from stepped
FSK and repeated pulses. The evidence retains the initial reads, longer
and shorter envelope fits, hand-reviewed portions, unresolved attempts,
and exclusions for coincident keying. In one recording, the same slow
phrase appears on two nominal frequencies about 2.60 kHz apart. Their
keying is synchronous and their envelope correlation is 0.85–0.90.
Their physical times were deduplicated against each other and against
existing corpus clips. [Frozen copies and review evidence](review-evidence.tar.gz)

The review archive includes the RF search, pack construction, first
reader, adjudication and interference-check scripts. The
`hypotheses/` ledgers are discovery output. The `trials/` directories
have the mapping from anonymous WAVs to the native sample timeline,
review waveform SHA-256 values and the independent copies.
`accepted.jsonl` is the prepublication handoff and
`timed-cross-rf-exclusions.jsonl` records final matching-mark duplicate
checks. The top-level December 6 decision archive records the released
clips, final measurements and exact receiver settings.

The final Gqrx WAVs replay directly from the original native complex
float32 IQ. The 125 and 625 ksample/s recordings use the native sample
grid. For sources recorded at 10 Msample/s the receiver reconstructs
just the requested seconds of the previously documented
[November 29 band slices](../../nov29/iq-coverage.md) using the catalog's
slice center, passband, sample rate and fixed gain. Both stages use
overlapping transforms with 20 ms margins to preserve the native time
grid. The second stage applies the recorded FIR or Butterworth filter,
nominal pitch, center shift and fixed gain before 16-bit quantization.

```powershell
python -m benchmarks.cw.review.dec06-20m.replay recordings --format raw
```
