# How close is OpenSkydive to Skydive?

[简体中文](README.zh-CN.md) · [OpenAI launch study](https://openai.com/index/meet-skydive/) · [How Skydive works on desktop](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)

**Can the agent keep up as the screen changes? Can it finish the work while you steer?** OpenAI measures visual reaction and desktop task performance. We also test voice, corrections and stopping. We have no paired client run yet. The 178 ms visual demo and our 170 ms speech target start different clocks.

Run this from the repository root with Python 3.11+ and the standard library. The report reads local files, verifies the Omni archive and leaves your desktop untouched.

```sh
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json
python3 -B -m unittest discover -s Skydive
```

## What the public demonstration measures

In the [launch study](https://openai.com/index/meet-skydive/), OpenAI reports 17× and 26× faster reactions to new screen information for Skydive Default and Fastest respectively, relative to ChatGPT computer use on GPT-6.1 Terra Fast. The [60-second blue grid video](https://player.vimeo.com/video/1255220650?h=bb4965e9e1) supplies the first two numeric columns below. The last two come from [visible changes](../Product/latency/visible.csv) detected at 60 fps.

| Client | Card hits | Card mean reaction | Visible changes | Mean change interval |
| --- | ---: | ---: | ---: | ---: |
| ChatGPT computer use | 12 | 4,656 ms | 12 | 4,659.72 ms |
| Skydive Default | 210 | 276 ms | 210 | 284.68 ms |
| Skydive Fastest | 322 | 178 ms | 322 | 186.18 ms |

The script checks initial cells, frame order, changes and totals. Time from frame zero through the last change includes rendering and video sampling. The opening cell may already have been visible. Exact click times, misses and speech timing are unavailable. The closing cards were transcribed manually. [Frame detector](../Product/video_grid.py)

**What can our existing agents do?** In a [historical virtual board test](../Product/latency/README.md), Codex hit 5 with 5 misses and Claude Code hit 5 with 0 misses in a minute. Both saw the first five Fastest targets via PNG tool calls. Timing starts with the first image ready, then includes retries and redraws from the preceding hit. The report checks the expected cell at every attempt and retains time left after the last hit. These CSVs contain target IDs and recorded outcomes. They cannot independently verify click positions. This test used one run per client, a simulated focus delay and no continuous desktop video.

**Can it finish real work?** OpenAI reports [about 2 versus 11 minutes per task at similar accuracy](https://openai.com/index/meet-skydive/) on OSWorld 2.1. Our value is `null`. For a comparable study, pin the [2.1 environment](https://github.com/xlang-ai/OSWorld-V2/releases/tag/osworld-v2.1), reset each task, keep the upstream judge and report success across all attempted tasks, wall time by outcome, timeouts and side effects. Our [24 local file tasks](../Skydive-v2/README.md) cover regressions separately.

## Does keeping Claude Code or Codex connected help?

In the [sequential four-command test](../Product/direct-realtime/README.md), each client kept one process and temporary thread per session. Three sessions per path used synthetic Mandarin, local speech recognition and a virtual target. Each CLI received text and the same JPEG on every turn. The local control knew four phrases and the board layout. The values below are medians in milliseconds from the last voiced packet to a correct hit. All paths got 12/12 correct.

| Decision on each command | #2 | #3 | #4 | #2–4 within 170 ms | Actual median silence |
| --- | ---: | ---: | ---: | ---: | ---: |
| Claude Code · claude-opus-5-5 | 1,622 | 1,651 | 1,748 | 0/9 | 1,979 |
| Codex · gpt-6.3-astra | 2,543 | 3,573 | 2,850 | 0/9 | 4,021 |
| Local fixed grammar | 91 | 93 | 90 | 9/9 | 803 |

**800 ms was a minimum.** Speech resumed only after the previous hit. Request to complete decision took a median 1,191 ms for Claude Code and 2,463 ms for Codex, including client and network overhead. These [archived events](../Product/direct-realtime/results/spoken/) cannot isolate model compute.

A [different checkbox experiment](../Product/overlap-trials/README.md) used five sessions per client. The model picked allowed controls on command one (median 5.01 s Claude Code, 16.98 s Codex). Follow-ups ran locally with 800 ms of leading silence per command, a 60 ms simulated frame wait overlapping speech recognition and no fresh model decision. After the first result, playback continued without waiting for each hit. Commands 2/3/4 reached the virtual board in **142.2 / 140.3 / 143.7 ms** with the Claude Code plan and **140.9 / 142.2 / 140.5 ms** with the Codex plan. Hits met 170 ms in 30/30 cases, full completion including verification in 24/30. The tasks and model configurations differ. These numbers cover pre-approved controls only.

In [separate correction trials](../Product/strategy-interrupt/README.md), after a 250 or 400 ms pause the original click had already landed in all four cases. Reversing it and hitting the new target exceeded 170 ms each time.

## Where continuous control still fails

The [Omni archive](../Omni/README.md) contains three runs of one synthesized Mandarin sequence on a simulated keypad. Qwen2.5-Omni-7B received streaming audio and frames. With 800 ms gaps, median times from labeled speech end to a verified keypress were **130.1, 130.5 and 119.9 ms** for commands two through four. All nine had a matching candidate during speech. Zero presses occurred before the end. A matching proposal may still change.

- A target that flashed in the middle was correct 6/6 times. Corrections worked 3/3, with no superseded key pressed.
- **Speech stop failed 3/3 times**, with an extra key each time. A separate host guard replay cannot establish live stop reliability.
- [Skydive can start acting while you speak](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows). Test reversible effects before speech ends, stale clicks after corrections and unwanted edits separately. Mouse or keyboard takeover can pause actions and the pointer may resume. Measure residual effects and resumption separately from the Stop button, which ends the task. Physical takeover and official voice latency remain unmeasured.

## Bring two observer traces

```sh
python3 -B Skydive/report.py --pair official.json candidate.json --json
```

This optional scorer checks an **independent replication** of the visual task. It does not launch either client or authenticate the observer. Use an isolated desktop, a 16×16 board, the same prompt and display, and screen input only. Alternate client order across pairs. Record setup separately. A trusted board records every click and visible target in one monotonic clock. Keep the seed, future targets, coordinates and logs inaccessible to the clients. Save both raw traces, including failed runs. See the broader [collection protocol](../Skydive-v2/protocol.md).

Each file contains one JSON object with exactly these fields.

| Fields | Contract |
| --- | --- |
| `pair_id`, `host` | Same unique pair ID and anonymized host / OS / display / scale / network profile strings |
| `board_sha256`, `prompt_sha256`, `seed` | Identical across the pair, each 64 lowercase hex digits. Hash the judge build and exact UTF-8 prompt. Draw a fresh private seed per pair. |
| `client`, `build`, `model_speed`, `action_speed` | Nonempty strings. First file uses `Skydive`, its version, Default or Fastest, and Deliberate, Balanced or Fast. Second names your client, version/model and settings. |
| `setup_ms` | Nonnegative integer from launch request to ready, before first target |
| `events` | Ordered arrays of `[microseconds, kind, cell]`. First `[0,"show",cell]`, last `[60000000,"end",null]`. Strictly increasing integer times. |

Use [pair.cells(seed)](pair.py) on the judge. A cell is the first byte of SHA-256 of ASCII `seed:index` with decimal indices starting at zero. Skip consecutive repeats. Number cells 0–255 in row-major order. Record `show` on visible presentation and `click` at the observed cell (−1 off board). A miss leaves the target and clock unchanged. Only a hit permits a new target. The scorer reports hits, wrong clicks, clicks during redraw, time with no visible target, unfinished target age, first hit, mean and nearest-rank p95 over completed hits. An empty run gets zero hits and null latencies. Hand-authored unit fixtures exercise failures and never populate the report.
