# Experiment index and previous releases

[Current Skydive comparison](README.md) · [简体中文](README.zh-CN.md)

The instructions below describe earlier experiments. Check the linked report for its app version, input path and test conditions.

[Can an agent wait, continue and stop?](Product/interaction/README.md) Check real browser events for premature clicks, an incorrect field and an interrupted two-button task. The public versions use a synthetic spoken stop. Earlier failures and retries remain in the results.

[Four spoken commands on the same connection](Product/direct-realtime/README.md#four-spoken-commands-on-one-connection) gave warm medians of 1,651 ms for Claude Code and 2,850 ms for Codex. Neither CLI reached 170 ms on any of its nine warm turns. The fixed-grammar control reached 92 ms. These are synthesized Mandarin inputs and virtual clicks.

[Direct Realtime in an independent Swift host](Product/direct-realtime/README.md) measures the controller with a new image and decision at each click. The published minute uses a local JPEG detector and a virtual device. An optional provider mode requires separate API access.

[Does the seventh move stall?](Product/browser-2048/MINUTE.md) In six one-minute runs on a real 2048 page, all 90 gaps between six-key plans exceeded a second. Median gap was 3.04 s. See the timeline and separate tests for speaking during a burst and while the next plan is pending. Only the isolated test browser can renew the six-key budget.

[How quickly can Claude Code and Codex play six moves in 2048?](Product/browser-2048/README.md) In a headless browser, median gaps between planned keys were 107–108 ms. The first dispatch took 11–12 seconds after speech ended with the full page load. In a separate preloaded condition, 4 of 6 trials completed with median waits of 4.75 s for Claude Code and 6.00 s for Codex. See the board checks for how many keys actually moved tiles.

[Can the next three commands all land within 170 ms?](Product/overlap-trials/README.md) Five real sessions per client, a 60 ms simulated frame delay, and a separate check for rapid corrections and verified reversals.

[Can Claude Code and Codex prepare actions ahead of time?](Product/strategy-results/README.md) The three-way test compares a disconnected control, a verified first-turn strategy and fresh tool decisions. [Interruption trials](Product/strategy-interrupt/README.md) distinguish stopping the old action from reaching the new target.

[How fast are the second, third and fourth requests?](Product/voice-p0/README.md) Compare per-turn model decisions with controls nominated by the same agent, then replay a change of mind. The report includes rejected runs, first-frame delays and separate cancellation timings.

[Follow one correction from speech to a verified checkbox](Product/voice-revisions/README.md). Replay 20 synthesized commands against macOS dictation and a virtual device, including a 700 ms pause and three misheard names. The [separate real-session report](Product/voice-revisions/sessions/live-final/sanitized/README.md) tracks what Codex and Claude Code actually received, when they replied and which follow-up actions ran locally. Neither experiment measures official Skydive on the same machine.

## Streaming voice and screen experiment

[Audit the Qwen2.5-Omni-7B results](Omni/README.md) · [中文](Omni/README.zh-CN.md). One H200 ran three input modes on the same synthetic Mandarin clips and virtual keypad. Streaming hit all nine follow-up targets within 170 ms but failed all three stop commands without a host guard. Rebuild the scores offline with `python3 -B Omni/verify.py`. See the [separate stop replay and limitations](Omni/REPORT.md) before extrapolating to a desktop.

## What the numbers mean

- **Voice response.** Start at the last audio sample and end at the first correct input. Track early actions on unfinished commands separately. Our engineering target is 170 ms for simple local commands.
- **Visual reaction.** Start when a new target is available. The [OpenAI demonstration](https://player.vimeo.com/video/1255220650?h=bb4965e9e1) reports a 178 ms average for Skydive Fastest. This measures visual reaction during a running task.
- **Agent performance.** Have the selected agent inspect an image and choose the action. Report misses, timeouts and failed connections alongside latency. Local shortcuts have their own results.

[Can you correct an agent while it is still working?](Product/stream-results/README.md) Twelve background runs separate on-device transcription, delivery to a resumed client and the final answer. The test keeps transcription errors and format failures. It does not measure clicks.

[What happens on the second, third and fourth spoken request?](Product/warm-results/README.md) Compare repeated model calls with locally verified actions on controls selected by the same agent. Includes misheard commands and a separate interruption test.

[Can one decision handle a changing window?](Product/policies/README.md) Real Claude Code and Codex sessions select checkboxes on a virtual form that reorders after every click. The report also covers spoken corrections and offline icon tracking.

[First images, mid-turn redirects and three-click plans](Product/live-frames/README.md) separate the wait for a real agent decision from the simulated time between planned inputs.

[Compare default and quick actions in real Codex and Claude Code sessions](Product/agent-decisions/README.md). The new test asks the agent to find a plus sign among similar buttons and a blue distractor.

[Read the frame audit, real-session replay and speech experiments](Product/latency/README.md). The judge runs separately from OpenSkydive. The default offline test uses Python 3.9+ and the standard library. It needs no model, account, microphone or desktop control.

## Resumed sessions

[Background jobs and cancellations](Product/verified-plan/README.md) include failed runs and a [voice comparison in resumed Claude Code and Codex sessions](Product/verified-plan/sessions/README.md). The headless measurements separate model decisions, verified actions, receipt queries and reuse of named controls.

[Live agent results and reproduction](Product/live-results/README.md) compare real Claude Code and Codex sessions with local execution on a virtual board. See the per-trial data for Cursor Agent, OpenCode and Gemini CLI connection and task failures. The live runner is opt-in and can use account credits.

[OpenSkydive 0.8.0 measurements and reproduction](Product/session-results/README.md) cover visual reaction, voice correction, interruption failures and an in-memory test that needs no desktop access. The existing v0.1.0 results below describe an earlier checkout. Use the linked 0.8.0 product snapshot to reproduce those earlier checks.

## Release v0.1.0

The product and speech checks were run against [OpenSkydive v0.7.4](https://github.com/Nexting-ai/open-skydive/tree/v0.7.4). Use sibling checkouts or set `OPENSKY_SOURCE` to the product source directory. The standalone Python checks below work without the app.

| Check | Command from this repository | Recorded result |
| --- | --- | --- |
| [App and simulated MCP clients](Product/README.md) | `./check-product` | 49 groups passed |
| [Generated speech and background noise](SpeechInput/README.md) | `./SpeechInput/check` | 13 replays passed, including noise between two commands |
| Python scoring and adapter tests | Run both unittest commands below | 7 + 19 tests passed |

The first two checks need macOS and Swift. Speech replay also needs macOS 26, Swift 6.2 or newer, on-device Mandarin recognition and the Tingting and Meijia voices. These results cover scripted clients and synthetic audio. No live assistant accounts or physical desktop inputs were used.

## Run a paired check

From the repository root, use a new output directory for every run.

```sh
python3 -B -m unittest
cd Skydive-v2
python3 -B -m unittest
python3 -B replay_archive.py
base="$(mktemp -d)"
python3 -B run_pair.py "$base/pair" --seed 824517
cat "$base/pair/pair.md"
```

The two sample adapters deliberately disagree on revised approvals. Expect 24/24 and 18/24 on the virtual files. The separate **archived** 27-task check includes a blue grid, two voice tests and 24 file tasks. The slower-to-stop strategy clicked blue 14 more times after the instruction changed, even though it hit red sooner. Both adapters used scripted decisions. [Review raw trials and limitations](Skydive-v2/evidence/README.md).

## Connect an agent

Use the [stdio adapter protocol](Skydive-v2/adapters.md) for headless runs. Each trial launches an executable with your user privileges. Use trusted adapters and isolate untrusted models from the judge and its answers. A remote endpoint receives the selected test inputs and may charge for inference.

| Workstream | Entry |
| --- | --- |
| 65-trial plan and scoring rules | [Suite](Skydive-v2/README.md) · [Protocol](Skydive-v2/protocol.md) |
| Historical timing and model decisions | [Timing audit](Skydive-v2/audit.py) · [Re-score decisions](Skydive-v2/recheck.py) |
| 590 action and 480 session cases | [Dataset v1](Dataset-v1/README.md) |
| Speech input, background speech and noise | [On-device replay](SpeechInput/README.md) |
| macOS product and simulated MCP clients | [Product checks](Product/README.md) |
| Earlier interruption and grid baselines | [Scorer](score.py) · [Recorded events](results) |

## Local audio

The repository includes hashes, timings, prompts and generation scripts. It excludes system voice recordings, private runtimes, model weights and personal desktop captures. Planning and archived re-scoring use [reference metadata](Nexting-Voice/manifest.json). For **new** voice, check or all-track trials, generate local PCM first on macOS with Meijia and Tingting installed. Run from the repository root.

```sh
base="$(mktemp -d)"
python3 -B Nexting-Voice/generate.py "$base/audio"
export SKYDIVE_AUDIO="$base/audio"
python3 -B Skydive-v2/suite.py plan "$base/plan" --seed 824517
```

Keep that variable and the same files for both adapters and the comparison. Local synthesis can change the timing and hash. The sample voice recognizer requires additional [ASR dependencies](Skydive-v2/evidence/README.md). Never count an unsupported trial as a pass.

For a new Dataset v1 corpus, use a clean temporary copy on macOS with NumPy, Pillow and the voices listed in [audio.py](Dataset-v1/tools/audio.py). Run `Dataset-v1/build-local "$base/corpus"` with a new destination. This generates the stimuli, rebuilds the matching labels, checks integrity and creates a local viewer. Keep generated results separate from the frozen reference.

## 产品联调

先按上面的命令跑离线自检。评测代码和应用可以分别开发。需要验证浮窗时，在 macOS 上把[已验证的语音分支源码](https://github.com/Nexting-ai/open-skydive/tree/83edd081e3d2a6e37687ebe24bf4c66a4ad0252b)放在相邻的 open-skydive 目录，或设置 OPENSKY_SOURCE 指向该目录，然后执行 `./check-product`。默认只启动模拟客户端和本轮构建的工具进程。真实麦克风、桌面操作和外部模型需要单独验收。

[MIT License](LICENSE)
