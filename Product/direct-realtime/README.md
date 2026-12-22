# Direct Realtime control from a separate Swift host

Does the controller stall on the seventh click if every step needs a new observation? This macOS 14+ Swift 6 executable imports the [OpenSkydive AssistantCore library](https://github.com/Nexting-ai/open-skydive/tree/8f658297786cf75803ddacf004818d2de82fbc9d). It runs without launching either app, opening a window, reading a screen, using a microphone or sending system input.

## Four spoken commands on one connection

The host below imports the [shared recognizer](https://github.com/Nexting-ai/open-skydive/tree/8f658297786cf75803ddacf004818d2de82fbc9d/Sources/AssistantCore) from the same library used by the floating bar. Results from 2026-12-16 cover three sessions per path, four commands each. Each session uses a single client process and a new temporary thread. It receives the **recognized text** and the same JPEG on each turn. Neither CLI receives PCM, the target label, a list of coordinates or the scoring key.

| Decision path | Correct | First | Second | Third | Fourth | Warm median | Warm p95 | Warm ≤170 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Code, claude-opus-5-5 | 12/12 | 3188 | 1622 | 1651 | 1748 | 1651 | 3149 | 0/9 |
| Codex, gpt-6.3-astra | 12/12 | 4967 | 2543 | 3573 | 2850 | 2850 | 4911 | 0/9 |
| On-device fixed grammar | 12/12 | 104 | 91 | 93 | 90 | 92 | 95 | 9/9 |

Times are milliseconds from the last delivered 20 ms voiced packet to the first correct virtual hit. Per-position values are medians. Warm pools turns 2–4. The nearest-rank p95 on nine samples is the maximum. This small sample describes these runs only. The 170 ms number is a target. There is no official Skydive run under this timing protocol.

| Warm median by component, ms | Audio end to request | Request to complete decision | Decision to virtual input |
| --- | ---: | ---: | ---: |
| Claude Code | 368 | 1191 | 32 |
| Codex | 367 | 2463 | 32 |
| On-device fixed grammar | 61 | 0.06 | 32 |

The medians are calculated independently. The middle column includes client overhead, network and the full valid answer. The CLI paths use standard speech finalization and wait for the client on every turn. The local control gets a faster endpoint for an exact four-phrase vocabulary and knows the screen geometry. Both advantages matter. Removing the transcription delay alone would still leave both measured CLI paths over budget.

### How to interpret these results

- macOS synthesizes four Mandarin commands with Tingting into temporary WAV files. The probe trims quiet packet edges with RMS below 200 on the Int16 scale. It plays the packets into the shared speech pipeline at wall-clock speed. The board always has four identical red circles. A shuffled direction is used once per session. The fixed picture cannot tell the model which one to click, though the no-repeat schedule makes the last target predictable if the schedule is known.
- The virtual device validates the action before and after a 30 ms stand-in for focus preparation. The next utterance waits for both a hit and at least 800 ms of silence. Sessions measure sequential commands and exclude prewarming from the speech-end interval. Client startup differs across paths. They do not simulate arbitrary overlapping speech, a live mic, room noise or a physical screen.
- A turn times out 30 seconds after audio ends. The [scorer](voice_score.py) counts every planned utterance in the deadline denominator, keeps failed and missing turns, rejects duplicate traces and will not pool different models. Times use correct completed turns. The [nine event traces](results/spoken/) exclude audio, raw model responses, transcripts, session IDs and credentials. Early setup without the English speech pack failed before any utterance. The recorded suite uses installed Mandarin assets. One setup trial per local and Codex path preceded the three measured runs.
- For genuine in-flight cancellation and visible side effects, use the [paired browser tasks](../interaction/README.md). The client produces a plan. The host checks the cancellation signal and the browser independently records each change.

### Reproduce the speech test

Use macOS 26+, Swift 6.2+, a locally installed Simplified Chinese speech model and the Tingting voice. Run from this directory with the app checkout set as below. The two CLI options use your signed-in account and consume quota. Claude Code also needs Node and a client supporting safe mode. Specify the expected model ID to catch routing changes. Adjust it for your installation.

```sh
export OPENSKY_SOURCE=/absolute/path/to/open-skydive
swift build -c release
probe="$(swift build -c release --show-bin-path)/DirectRealtimeProbe"
mkdir -p runs
"$probe" --voice > runs/local-1.jsonl
"$probe" --voice --codex > runs/codex-1.jsonl
"$probe" --voice --claude "$(command -v claude)" claude-opus-5-5 > runs/claude-1.jsonl
python3 -B voice_score.py runs/codex-1.jsonl
python3 -B -m unittest test_score test_voice_score
```

For a replay, run `python3 -B voice_score.py results/spoken/claude-*.jsonl` or select the codex or local files. A separate opt-in `--voice --provider MODEL` sends actual synthetic audio and the JPEG on one Realtime socket using OPENAI_API_KEY. The probe rejects supplemental text. No provider run is included because this environment had no API key. It never falls back to the local rule. The minute measurement below predates these voice tests.

## One minute of local loopback

**No model inference or speech recognition was measured.** In this run the loopback decoder found the red pixels in each transmitted JPEG. The virtual device waited 30 ms to model the Mac focus settling period. The controller allows at least 150 ms between consecutive clicks and overlaps that delay with preparation. This explains most of the time below. OS scheduling and JPEG work contribute additional variation. There is no real Mac focus check or window server in the test.

[Raw events](results/loopback.jsonl) · [Scorer](score.py) · [Host](Sources/Probe.swift) · [Renderer and loopback decoder](Sources/Board.swift)

| Interval | Samples | Median | p95 | Longest |
| --- | ---: | ---: | ---: | ---: |
| Hit to next hit, excluding six-step boundaries | 330 | 151.79 ms | 153.27 ms | 153.90 ms |
| Hit 6 to 7, 12 to 13 and so on | 65 | 151.86 ms | 153.41 ms | 156.01 ms |
| New target to hit after warmup | 395 | 150.81 ms | 152.84 ms | 155.93 ms |
| Request to loopback decision | 397 | 0.65 ms | 1.04 ms | 2.34 ms |
| Decision to hit | 396 | 148.16 ms | 150.35 ms | 152.76 ms |

The first hit took 35.41 ms from the start of the trace. The first six-step boundary took 152.62 ms. In the following 60 seconds the host reached 396 hits including the first. Target 397 had a decision pending dispatch at cutoff and earned no credit. All 395 completed intervals between hits fell within 170 ms. The result only establishes continuity with a fast local decision source. It cannot establish real model latency, end-of-speech latency, performance on a real desktop or parity with another product.

## Reproduce

Place the two repositories next to each other or set `OPENSKY_SOURCE` to the absolute path of a matching OpenSkydive checkout. The original loopback used [this earlier core](https://github.com/Nexting-ai/open-skydive/commit/edd0bf7d5ec83b61d08540df34beffd95a8d967a) with [its matching probe](https://github.com/Nexting-ai/open-skydive-bench/commit/f5890a7dfe0031787dd28276db38b62821d1c592). From this directory, run

```sh
python3 -B score.py results/loopback.jsonl
python3 -B -m unittest -v test_score
swift build -c release
probe="$(swift build -c release --show-bin-path)/DirectRealtimeProbe"
mkdir -p runs
"$probe" > runs/local.jsonl && python3 -B score.py runs/local.jsonl
```

For a short diagnostic pass, give both the binary and scorer `--window-ms 2400`. The scorer flags short runs separately.

### Optional real provider

This path sends synthetic images, the task, and host feedback to the OpenAI Realtime service. It uses the API account in the environment and can incur charges for repeated image and response requests. No key is required to replay the included data. For a provider run, make `OPENAI_API_KEY` available privately and set `REALTIME_MODEL` to an image-capable Realtime model on the account. Run the following in the same shell as the build.

```sh
"$probe" --provider "${REALTIME_MODEL:?select an available Realtime model}" > runs/provider.jsonl &&
  python3 -B score.py runs/provider.jsonl
```

The provider receives the same images and text on one WebSocket. Only the loopback path invokes the JPEG decoder. Missing credentials fail before connection. Wrong actions, invalid responses, early termination and timeouts fail the run. Keep partial traces and stderr with the trial count. No provider run is included here. The host uses typed instructions for both paths.

## What counts

- The first target is generated before session setup. Timing includes initial rendering and connection. The 60-second window begins at the first correct input. A monotonic clock timestamps each line. The trace ends after the window and pending work is canceled.
- Each target is one red disc on white at one of four positions. Only a correct hit unlocks a random different position. Expected directions stay in the scorer and device. The service sees a JPEG without position labels. A response must identify the right area, then pass through the controller before the device independently checks the click coordinates.
- Sixes are reporting intervals only. The host never precomputes six actions or renews a grant. A new target starts a new decision. One late unfinished target can remain at cutoff. The scorer reports tail idle time, failures, per-boundary gaps, thresholds and separate decision and dispatch times.
- The [existing agent experiment](../browser-2048/MINUTE.md) uses another task, actual agent clients and a browser. Its times cannot be subtracted from this loopback run. Direct speech, interruption and client comparisons need their own measurements.
