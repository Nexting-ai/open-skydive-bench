# OpenSkydive Bench

**How close can your agent get to [Skydive](https://openai.com/index/meet-skydive/)?** Can it click a target that just appeared, finish a real task correctly, and change course when you speak over it? This independent benchmark separates those questions so a fast local shortcut cannot stand in for a model making a new decision.

[简体中文](README.zh-CN.md) · [Skydive results and protocol](Skydive/) · [Add OpenSkydive to your agent](https://github.com/Nexting-ai/open-skydive/blob/v0.9.0/docs/integrate.md) · [All experiments](ARCHIVE.md)

## Start with the Skydive comparison

| What matters | What OpenAI reports | What we have measured |
| --- | --- | --- |
| React to new information | In the [one-minute demo](https://player.vimeo.com/video/1255220650?h=bb4965e9e1), Default hits 210 targets at 276 ms on average. Fastest hits 322 at 178 ms. | [Replaying the same target order](Product/latency/README.md) with a virtual grid and sequential screenshots, Codex hit 5 and missed 5. Claude Code hit 5 and missed 0. One run each. |
| Finish the whole task | [OSWorld 2.1](https://openai.com/index/meet-skydive/) measures success and duration together. OpenAI reports about 2 minutes per task, down from about 11 with earlier computer use at similar accuracy. | **No matched OSWorld result.** Our [24 file tasks](Skydive-v2/README.md) test regressions. [Browser trials](Product/interaction/README.md) check actual edits and clicks. |
| Steer while it works | [Skydive can start before you finish speaking](https://learn.chatgpt.com/docs/features/skydive). You can change an instruction, take over or stop. | [Trace a correction](Product/voice-revisions/README.md) and [inspect an interrupted browser task](Product/interaction/README.md). Physical takeover and official end-of-speech latency remain unmeasured. |

These are separate observations. OpenAI streams live video. Our archived agents received individual PNGs. The [frame audit](Skydive/README.md) separates the final scorecards from visible redraws. We have no same-machine speed ratio.

## Rebuild the report offline

Python 3.11+ and the standard library are enough. No GPU, API key, microphone, display or desktop client is used.

```sh
git clone --depth 1 --branch v0.2.0 https://github.com/Nexting-ai/open-skydive-bench.git
cd open-skydive-bench
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json > report.json
```

This checks archived events and recomputes scores. It does not launch Skydive or perform fresh inference. Unmeasured results remain `null`. [See the evidence and scoring rules](Skydive/README.md).

## Why do some voice tests look faster?

**178 ms** is a visual mean from the Skydive Fastest demo. **170 ms** is our engineering goal from the end of a spoken request to the first correct input. Here are the medians for requests 2–4 in separate experiments, in milliseconds. All use synthesized Mandarin and virtual input.

| Decision path | Second | Third | Fourth | Correct within 170 ms |
| --- | ---: | ---: | ---: | ---: |
| [Claude Code decides each time](Product/direct-realtime/README.md) | 1,622 | 1,651 | 1,748 | 0/9 |
| [Codex decides each time](Product/direct-realtime/README.md) | 2,543 | 3,573 | 2,850 | 0/9 |
| [Claude Code prepares controls, Mac rechecks](Product/overlap-trials/README.md) | 142 | 140 | 144 | 15/15 |
| [Codex prepares controls, Mac rechecks](Product/overlap-trials/README.md) | 141 | 142 | 141 | 15/15 |
| [Qwen2.5-Omni-7B, streaming keypad](Omni/REPORT.md) | 130 | 130 | 120 | 9/9 |

- **Fresh decisions** waited for the previous hit and at least 800 ms of silence. Reusing a connection still left seconds of reasoning and tool latency.
- **Prepared controls** used fixed 800 ms gaps after setup. The agent identified a bounded set of checkboxes. The Mac verified and clicked them locally. Only 24/30 also finished verification and cleanup within budget. Models, tasks and schedules differed across studies.
- **Corrections expose a limit.** With a 250 or 400 ms pause before the revision, [four trials](Product/strategy-interrupt/README.md) had already clicked the original target. All four needed to undo the click, then exceeded 170 ms in reaching the replacement.
- **Omni** replayed one sequence three times on an H200. Correct drafts appeared early in 9/9 follow-ups, but no key was pressed before speech ended. The model corrected 3/3 requests and **failed 3/3 standalone stops**. A later stop guard was tested separately. [Recompute 108 scores](Omni/README.md).

## Test your agent

1. [Run the paired visual protocol](Skydive/README.md). Collect observer logs on an isolated desktop for Skydive and your agent, with identical tasks and fresh hidden targets. Pass them to `python3 -B Skydive/report.py --pair official.json candidate.json`. The scorer checks timing and matching conditions. Client identity is self-reported.
2. [Exercise your adapter offline](Skydive-v2/adapters.md). Use the [sample pair](ARCHIVE.md#run-a-paired-check) before connecting a model. Keep setup, wrong clicks, unfinished targets, retries and timeouts.
3. [Check the interaction](Skydive-v2/acceptance.csv). Ask for guidance without editing a chart, then ask for an edit and move the legend mid-task. Verify the saved result. Test taking over separately from pressing Stop. [Skydive controls](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)

[Historical experiments](ARCHIVE.md) · [Methods](Skydive-v2/protocol.md) · [MIT](LICENSE) · Independent project, unaffiliated with OpenAI.
