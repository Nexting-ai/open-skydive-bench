# Resumed session benchmark · 2026-12-15

[Product snapshot](https://github.com/Nexting-ai/open-skydive/tree/5e397d241298ba6cb94bc5055847f3d6483a3e0b) · [Speech and window harness](../SessionReplay.swift) · [Scoring](../session_cases.py)

These are component measurements. No live user chats or microphone recordings were used. The test selects a synthetic local session through BarController. It passes stable Apple dictation output directly to the shipping SessionAction and SessionExecutor, using LiveLoop with either a simulated target or a window-specific driver. It does not benchmark a paid model, the built-in MacDesktop full-display driver, the time to obtain consent, or a real client turn. The engine labels are fixtures paired with different voices, so do not rank the clients by these times.

## Visual reaction

A moving blue square is rendered on a 16 × 16 board in a 512-point test window. The timer starts in the view's drawing callback and ends on a correct mouse-down. It is not a physical display timestamp. Five consecutive bursts of five use the same seed, with three initial warmups. The 22 scored cell IDs match the first 22 in the [historic target sequence](../../BlueGrid-Comparison/nexting-60s.csv). Burst boundaries are included. The automatic test runner initiates each burst. There is no continuous unlimited loop in the product.

| Run | Hits | Scored | Mean | Median | P95 |
|---|---:|---:|---:|---:|---:|
| [Earlier build](gridtest.csv) | 25/25 | 22 | 233.73 ms | 213.23 ms | 319.92 ms |
| [0.8.0](grid.csv) | 25/25 | 22 | 182.62 ms | 162.43 ms | 264.79 ms |

The later build requests fallback refresh after 30 ms for a moving target, down from 90 ms. A changed image and a distinct target are still required. Each row is one short run and does not isolate all sources of variation.

[OpenAI's release](https://openai.com/index/meet-skydive/) measures new visual information to click. The [project's transcription of the demo](https://github.com/Nexting-ai/open-skydive/blob/5e397d2/README.zh-CN.md#蓝块点击速度对比) gives 276 ms for Skydive Default and 178 ms for Fastest. Those tasks include general model inference. Our local detector uses a constrained shape and color and the window adapter. Neither a speed ratio nor a general agent ranking follows from these numbers. The official app did not complete warmup in this run. No official speech measurement is available here.

## Voice correction

Each sample pairs continuous clicks on blue with a correction to red, triggered after the first blue receipt. Audio uses real-time 20 ms blocks. The new command must stop the old burst, hit red once and leave no extra clicks. Timestamps are in milliseconds. Start and end times use the matching PCM manifest and the playback clock, with about one audio block of uncertainty. Brake means the local voice-activity callback, not semantic understanding or proof of a remote cancellation. Completed actions are checked separately.

| Evidence | Passed / planned | Median brake | Median speech end to red |
|---|---:|---:|---:|
| [First implementation, real window](window-prototype.csv) | 6/6 | 60.03 | 590.02 |
| [Intermediate build, real window](window-intermediate.csv) | 1/6 | — | — |
| [0.8.0, real window](window-final.csv) | 1/6 | — | — |
| [0.8.0, simulated target](simulated.csv) | 6/6 | 59.49 | 527.70 |

Five intermediate runs reported an interruption. The final window run saw a capture failure, one correct pair, then an interruption. It stopped before the other three cases to respect takeover. The single completed correction took 743.38 ms after speech ended. There is no reliable final-build real-window median. The simulated run uses in-memory image feedback and a 30 ms focus delay. Its six corrections took a median 493.66 ms from speech end to stable text and 33.71 ms from stable text to simulated red. The samples do not establish how a real client handles background conversations, free-form edits or saving a document.

## Reproduction

Use macOS 26 with Swift 6.2 or newer, the Mandarin on-device recognizer and the Tingting and Meijia voices. Set OPENSKY_SOURCE to the linked product checkout if not adjacent. The runner checks sample hashes against the manifest before scoring. Different system voices may generate incompatible samples.

```sh
samples="$(mktemp -d)/samples"
python3 -B Nexting-Voice/generate.py --reference "$samples"
export OPENSKY_VOICE_SAMPLES="$samples"
./check-product --simulate
```

The two optional real-window checks require an existing NextingRealtime window driver via OPENSKY_NEXTING. That separate binary is not bundled. Run only on an idle test Mac. Both checks create small test windows and use their specific process and window IDs. They never fall back to global input. Neither check starts the official app or covers the desktop.

```sh
./check-product --grid
./check-product --sessions
```
