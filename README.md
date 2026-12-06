# MorseDecode

MorseDecode decodes keyed Morse code (CW) in real time. The browser app and
terminal UI use the same JavaScript decoder. The browser follows one carrier
inside the selected passband. The terminal can run several passbands in parallel.

## How decoding works

MorseDecode follows the station's pitch, checks for weak marks inside fades,
and scores whole sequences of Morse characters. It updates its estimates as
audio arrives, so an ambiguous mark can be resolved by later timing evidence.

- **Carrier acquisition and tracking.** A bank of Goertzel filters measures
  overlapping Hann-windowed frames. The default search uses 50 ms windows and
  5 ms hops. The decoder ranks tones by how much their power changes as the
  key goes up and down, relative to the noise floor. When two distinct
  carriers compete, it limits how much a quiet noise floor can boost a weak
  carrier's rank. Within a single spectral peak it uses the full contrast
  to locate the tone. It follows pitch drift and can acquire a reply at a different
  pitch in filtered receiver audio, checking for overlap to avoid switching
  to a competing station. It downsamples with an anti-alias filter when the
  passband allows.
- **Adaptive keying detection.** The decoder uses separate thresholds for
  key-down and key-up and rejects brief spikes. It uses shorter measurement
  windows to resolve fast dits and longer ones to isolate weak tones. On
  filtered receiver audio it measures noise on both sides of the carrier
  and can recheck ambiguous bursts with a longer window for finer frequency
  resolution to tell broadband hiss from a keyed tone. A second detector
  estimates the local key-up and key-down amplitudes and checks that the
  resulting pulse lengths and gaps fit Morse timing.
- **Carrier phase tracking and fade recovery.** The decoder can fit the
  carrier's residual frequency and phase from the complex Goertzel output.
  When that fit holds, it can use energy aligned with the carrier phase as
  signal evidence and the perpendicular component as a noise estimate. It
  can also track phase locally as it drifts. When coherence is poor, such
  as when phase restarts on each mark, the decoder can use magnitude. A
  short lookahead lets the keying threshold follow fades. For regular
  sending, the decoder can fit a dit clock from keying edges and combine
  evidence over each dit to recover a mark that falls below the ordinary
  threshold, such as the middle dit of an S.
- **Adaptive timing.** The decoder tracks sending speed from recent marks
  and gaps. It compares rising-edge intervals to distinguish long key-downs
  from a faster sender. For rapid keying, an 18 ms window can resolve
  independently measured dot and dash cycles up to 65 WPM in automatic mode.
  It estimates dit, dah, and intra-character gap durations, and
  learns letter spacing separately to handle longer Farnsworth gaps. In
  noise it gives extra weight to the time from one mark's start to the next.
  That measurement is less sensitive to a threshold shift that lengthens a
  mark and shortens the following gap.
- **Minimum-cost search over Morse sequences.** After splitting the stream
  at long gaps, the decoder tries every valid Morse pattern at each possible
  character boundary. Dynamic programming keeps the lowest-cost path to
  each mark boundary and finds the exact minimum under the timing model.
  This lets it decide dot versus dash and element versus letter gap together.
  The current word can be revised as more timing evidence arrives.

See the [decoder benchmarks](docs/decoder-benchmarks.md) for tests covering
weak CW, fading, phase resets, interference, and field recordings.

## Browser app

Open the [live MorseDecode web app](https://parsimo2010.github.io/MorseDecode/)
to start decoding. To build a local copy, run this command with Node.js 24 from
the checkout. The build has no package dependencies.

```bash
node web/build.mjs
```

Open `dist/index.html` in desktop Chrome. You can copy this single HTML file
to another computer. The stylesheet, decoder, and audio capture code are
embedded. The browser processes the audio locally and runs without Node.js
or Python after the build.

Select an audio input, click **Start listening**, and grant microphone access.
Play a keyed CW signal within the selected frequency range (400–1000 Hz by
default). The page shows the carrier frequency estimate, speed in WPM, and
transcript. Click **Stop** to finalize the transcript. If the browser blocks
microphone access for a local file, serve `dist/` on localhost and open
`http://127.0.0.1:8000/`.

```bash
python -m http.server 8000 --bind 127.0.0.1 --directory dist
```

### Decode WebSDR or another browser tab

In desktop Chrome or Edge, start the audio in the WebSDR tab. In MorseDecode,
select **Browser tab audio** under **Audio input** and click **Start listening**.
Choose the WebSDR tab in the browser picker and enable **Also share tab audio**.
You can keep listening through your headphones while MorseDecode decodes the
tab’s audio locally. Click **Stop** when you are done.

### Publish and install on a phone

The live app is hosted on GitHub Pages. To publish an update, run **Publish
MorseDecode to GitHub Pages** from the repository’s **Actions** tab. To publish
a fork, first choose **GitHub Actions** under **Settings → Pages → Build and
deployment**. The workflow uploads the static build output. You can also serve
the contents of `dist/` over HTTPS on any static host.
[GitHub Pages publishing guide](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

- **Android (Chrome)** — Open the HTTPS page, open the three-dot menu, and choose
  **Install app** or the install option under **Add to Home screen**. [Chrome help](https://support.google.com/chrome/answer/9658361?co=GENIE.Platform%3DAndroid)
- **iPhone (Safari)** — Open the HTTPS page, tap **Share**, choose **Add to Home
  Screen**, enable **Open as Web App** if offered, and tap **Add**. [Apple help](https://support.apple.com/guide/iphone/open-as-web-app-iphea86e5236/27/ios/27)

Open the app and allow microphone access when prompted. Keep the app in the
foreground while listening. After the first online load finishes caching the
app, it can reopen offline.

## Terminal UI

Install Python 3.10+ and Node.js 24, with `node` on your PATH. From the checkout:

```bash
python -m pip install -e .
morsedecode --help
```

The terminal takes audio from a device, a file supported by libsndfile, or a
raw PCM stream. Its Rich display shows each passband's current carrier, signal
contrast, estimated speed, detected callsign, and decoded text.

```bash
morsedecode --list-devices
morsedecode
morsedecode --device "Microphone (Senary Audio), MME"
morsedecode --file recording.wav
morsedecode --stdin --sample-rate 44100 < recording.pcm
morsedecode --file recording.wav --log decode.log --log-format jsonl
```

When logging is enabled, files rotate at 10 MiB by default. Archives sit next
to the active log and retain its extension; a timestamp and, if needed, a
sequence number distinguish them. Set `[log].rotate_mb` to 0 to disable rotation.

### Reconstruct a QSO

Record receive copy with `--log rx.jsonl --log-format jsonl`. The log
timestamps decoder output in UTC and marks it as `rx`. Export transmit
events from your keyer or log them separately in UTF-8 JSONL. Each event
needs the keyed text and an ISO 8601 timestamp with a UTC offset. Add
`freq_hz` if the keyer records it.

```json
{"timestamp":"2026-11-23T19:00:00.125Z","direction":"tx","text":"CQ CQ DE W1AW"}
```

```bash
morsedecode --replay rx.jsonl --tx-events tx.jsonl > qso.jsonl
morsedecode --replay qso.jsonl --replay-speed 1
```

Combine rotated receive files before replaying a session that spans
multiple files. Legacy receive timestamps without an offset use the
replay machine's local timezone. Use synchronized clocks on the keyer
and receiver. Receive timestamps mark when copy was emitted by the decoder.

### Audio input

Use a device name from `--list-devices`. If several devices match the name,
append the host API shown in the error, as in the example above.

Stdin expects raw signed 16-bit mono PCM in the host's byte order
(little-endian on Windows). Set `--sample-rate` to match the stream.
Stdin defaults to 44,100 Hz. Live input uses the device's default rate unless
you override it, and file input uses the recording's rate. From PowerShell,
run the stdin example through Command Prompt.

```powershell
cmd.exe /c 'morsedecode --stdin --sample-rate 44100 < recording.pcm'
```

### Network PCM

Use `--network tcp://HOST:PORT` to connect to a PCM producer, or
`--network udp://BIND:PORT` to receive UDP datagrams. Both use signed
16-bit little-endian mono PCM with no header. Set `--sample-rate` to the
sender's rate, which defaults to 44,100 Hz. Use either of these commands
with a producer configured for 8 kHz mono PCM.

```bash
morsedecode --network tcp://127.0.0.1:7355 --sample-rate 8000
morsedecode --network udp://127.0.0.1:7355 --sample-rate 8000
```

TCP flushes the transcript when the producer closes the stream. UDP runs
until Ctrl-C. Each UDP packet must contain whole samples. Use a single sender
and a trusted network since UDP has no authentication, sequencing, or loss
recovery. Either endpoint may be set as `[input].network` in TOML. Clear
any file, stdin or explicit device selection before using a network source.

### Passband settings

The terminal defaults to three 200 Hz passbands over 400–1000 Hz. Use this
command to match the browser's default single passband.

```bash
morsedecode --freq-min 400 --freq-max 1000 --channel-width 600
```

Identical PCM samples, sample rate, and decoder settings produce the same
results regardless of input chunk size. For the same behavior, match the
passband and leave terminal decoder overrides unset. Both interfaces inherit
the core's defaults, including automatic gain control (AGC) off.

### Monitor a receiver from another computer

Launch the terminal receiver with `morsedecode --monitor-port 8765`. It prints
a browser URL with a per-session viewer token after the `#`. The page refreshes
carrier, signal contrast, speed and the latest decoded text twice a second.
From another computer, forward the receiver's loopback port over SSH.

```bash
ssh -N -L 127.0.0.1:8765:127.0.0.1:8765 USER@RECEIVER
```

Open the printed URL in the viewer's browser while the tunnel is running.
Give SSH access and the printed token only to authorized viewers. Start a new
receiver session to replace its token. The monitor serves the receiver's
latest snapshot and closes when the terminal receiver exits.

### Configuration

Use [morsedecode.example.toml](morsedecode.example.toml) as a reference. The
terminal loads `%APPDATA%\morsedecode\config.toml` on Windows. On macOS and
Linux it loads `$XDG_CONFIG_HOME/morsedecode/config.toml` when
`XDG_CONFIG_HOME` is set and `~/.morsedecode.toml` otherwise. An explicit
`--config` file must exist and overrides the default file. CLI flags override the
corresponding settings. If multiple input sources are configured, file input
takes precedence over stdin, followed by live device input.
In TOML, set `[input].device` to a name or to the unquoted integer index
shown by `--list-devices`. The `--device` flag takes a name.

The shared core supplies defaults for both interfaces. It searches for carriers
with a 50 ms Hann window, a 5 ms hop, and search-tone spacing of at most 12 Hz.
Once it finds a carrier, it can use a shorter window for fast elements or a
longer one for weak signals. Lower
`--on-db` and `--off-db` values increase sensitivity on the historical 24/20
scale. The JSONL field `snr_db` reports the decoder's signal contrast in dB.

Remove `beam_width`, `histogram_bins`, `estimator_decay`, `outlier_pct`,
`silence_reset_s`, `rewind_buffer_s`, and `ambiguity_factor` from older TOML
files. The current decoder ignores these retired settings. The legacy
`--beam-width` flag is accepted with a warning.

## Wideband SDR recordings

Use the offline pipeline to search Gqrx IQ and USB captures for CW, isolate
each candidate carrier, and decode it with the shared decoder.

```powershell
python -m pip install -e ".[wideband]"
python -m morse_decode.wideband "recordings/gqrx*.wav" --output decode-output --workers 4
```

Each capture gets a JSON report and a mono WAV per candidate. The pipeline
also accepts native Gqrx IQ `.raw` files. [Capture settings, results and benchmark workflow](docs/gqrx-recordings.md)

To collect new benchmark passages from the checkout, run the targeted search on an original capture. It masks previously scored time/frequency intervals, retries weak carriers with longer coherent averages, and writes anonymous WAVs spanning weak, uneven, slow and fast keying for independent transcription. [Survey results and review workflow](benchmarks/cw/review/targeted-rescan/README.md)

```sh
python -m benchmarks.cw.find_candidates path/to/capture.wav --weak --pack-size 40 --output candidate-survey
```

## Shared decoder

[`morse_decode/core/decoder.mjs`](morse_decode/core/decoder.mjs) is the
reference implementation. The terminal routes PCM to the core through a
persistent Node.js process. The web build embeds the same module in a dedicated
worker. An AudioWorklet captures and forwards browser audio.

Changes to gain control, detection, timing, or Morse decoding belong in that
module. Rebuild the static HTML with `node web/build.mjs` after changing it and
rerun the Pages workflow to update a published site.

## Testing

```bash
python -m pip install -e ".[dev]"
python -m pytest
node tests/performance.mjs
node --test tests/browser.test.mjs
node web/build.mjs
```

Pushes and pull requests run the functionality suite, including four short
off-air passages from one recording, the browser tests and the web build.
Run `python -m pytest -m "not accuracy"` locally for the same Python checks.
For the full field and synthetic regressions, run the commands above or select
**Actions → Regression checks → Run workflow** on GitHub. Both paths cover
Windows and Linux, Python 3.10 and 3.14, and Node.js 24 in CI.
[Workflow](.github/workflows/checks.yml)

The terminal integration tests exercise file and stdin input, multiple
simultaneous carriers, final transcript logging, and exact parity with the
web worker built into the standalone HTML. The shared decoder regression
suite measures character error rate on seeded CW audio with noise, changing
speed, timing jitter, fading, and interference. The recordings benchmark
downloads public W1AW practice recordings and their transcripts. See the
[benchmark results and methodology](docs/decoder-benchmarks.md) for accuracy,
real-time costs, and how to repeat the browser measurement.

The repository includes **5,563 reviewed field WAVs**. The latest rescan of 24
originals added 98 previously unscored passages, including readable weak CW
at 1.7 dB and fast sending at 60 WPM. The shared decoder copied 5,309 field
clips exactly and made 548 edits in 41,121 reference characters (1.33% CER).
A separate **516-clip synthetic suite** pairs 12 receiver-matched interventions
with 43 field controls to measure the effects of noise, QRM, speed and timing.
[New field passages and coverage](benchmarks/cw/review/targeted-rescan/README.md) · [Synthetic audio and results](benchmarks/cw/synthetic/README.md)

Run
`python tests/recordings.py --utah --baseline 89ca669` to compare the current
decoder with the previous decoder on the same audio and labels. The historical
`--utah` option runs the entire field corpus. The public corpus
also has a standalone scorer for other CW decoders, an importer for reviewed
recordings and a portable SQLite export.
[Benchmark another decoder](benchmarks/cw/README.md) · [Morning transcripts and results](docs/utah-morning.md) · [Earlier transcripts](docs/utah-websdr.md)

Ongoing work is tracked in the [GitHub issue tracker](https://github.com/parsimo2010/MorseDecode/issues).

## License

MIT
