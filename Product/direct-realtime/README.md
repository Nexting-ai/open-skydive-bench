# Direct Realtime control from a separate Swift host

Does the controller stall on the seventh click if every step needs a new observation? This macOS 14+ Swift 6 executable imports the [OpenSkydive AssistantCore library](https://github.com/Nexting-ai/open-skydive/commit/edd0bf7d5ec83b61d08540df34beffd95a8d967a). It runs without launching either app, opening a window, reading a screen, using a microphone or sending system input.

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

Place the two repositories next to each other or set `OPENSKY_SOURCE` to the absolute path of a matching OpenSkydive checkout. Use the linked commit for this result. From this directory, run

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
