# MorseDecode development

## CW survey scope and usage

For decoder improvement, start from the existing catalog. Mask reviewed time and frequency regions on the original recording clock before extracting candidates. Leave other frequencies at the same time eligible. Use one ordinary pass and one broader pass over uncovered regions for weak, irregular and extreme-speed CW. Once useful difficult examples are present, freeze the accepted set and move on to training and matched evaluation.

Do not pursue exhaustive recall, repeated blind audits, extra search variants or parallel paid reviewers by default. A long deadline is a ceiling. If more work could change a decision, state what it would change and the proposed cost limit, then get approval before expanding. Keep logs local, return short summaries and reuse cached predictions. Report remaining gaps. Preserve uncertain or unreviewed status when the review budget ends.

Keep detection and first readings independent of MorseDecode and CWformer predictions. Give reviewers anonymous audio and measured marks. Freeze their literal copies before comparison. Never use a production decoder to seed or resolve a reference.

TODO Adapt `review-cw` to a local LLM for blind transcription with fresh contexts and recorded model settings. Check agreement against a small existing blinded set before routine use. Reserve Astra for reasoning. If the local reader is unavailable, leave the queue pending without silently switching to a paid model.

Use the regular Git checkout at `C:\Users\c10ha\MorseDecode` on this Windows machine. If that checkout is missing, clone `parsimo2010/MorseDecode` into that path. If the current session cannot access it, tell the user so they can open the checkout with the correct permissions. Use the user's normal Git workflow and verify the working tree and remote before making changes.

- Use Node.js 24 for the shared decoder, web build, and terminal integration tests. Install Python development dependencies with `python -m pip install -e ".[dev]"` and run `python -m pytest` from the repository root.
- Keep decoding behavior and defaults in `morse_decode/core/decoder.mjs`. The terminal bridge forwards explicit config overrides. The browser bundles the core through `node web/build.mjs`. Run `node tests/performance.mjs` for regression checks and use [the decoder benchmarks](docs/decoder-benchmarks.md) to compare accuracy and CPU time before shipping a detector change.
- Use the [public recording corpus](benchmarks/cw/README.md) for field regressions. Compare the same labeled WAVs with `python tests/recordings.py --utah --baseline REV`.
- Build the portable HTML and static hosting assets with `node web/build.mjs`. Open `dist/index.html` directly in Chrome to check local-file mode.
- To check installation and offline loading, serve `dist/` with `python -m http.server 8000 --bind 127.0.0.1 --directory dist` and open `http://127.0.0.1:8000/` in Chrome.
- Track unfinished work in GitHub Issues. Link to the issue when the source needs more context.
- Keep decoder changes deterministic and preserve the Python CLI's existing entry points.
