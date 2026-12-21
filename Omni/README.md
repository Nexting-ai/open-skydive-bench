# Can a model revise a click while you speak?

**English** · [简体中文](README.zh-CN.md) · [Research report](REPORT.md) · [Inference code](https://github.com/Nexting-ai/open-skydive/tree/codex/omni-kernel/research/omni)

One NVIDIA H200, one Qwen2.5-Omni-7B checkpoint, three ways to process the same Mandarin commands. While the speaker talks, the model can propose a key and change its mind. The virtual keypad waits for six quiet audio packets before committing.

**Streaming hit 9/9 follow-up targets within 170 ms. The same model failed 3/3 stop commands.** Each stop produced an extra keypress. These are three repetitions of one four-command recording and one separate correction-and-stop recording. No desktop, live microphone, remote agent or official Skydive session participated.

| Input | Command 2 | Command 3 | Command 4 | Correct within 170 ms | Stop success |
|---|---:|---:|---:|---:|---:|
| Transcript | 197.7 ms | 3 misses | 186.2 ms | 0/9 | 0/3 |
| Audio after confirmation | 174.2 ms | 173.1 ms | 162.1 ms | 3/9 | 0/3 |
| Streaming audio | 130.1 ms | 130.5 ms | 119.9 ms | 9/9 | 0/3 |

Each time is the median from labeled speech end to a correct virtual keypress with matching readback. The four commands have 800 ms gaps. Misses stay in the denominator. A [separate CPU replay](results/guard-replay.json) with a host stop detector blocked all three extra presses. The protected path still needs an end-to-end GPU measurement.

## Verify the results

From the root of this repository with Python 3.11 or newer, run the following. The verifier uses the standard library, reads local files and prints the result. No account, model, GPU, microphone or desktop access is needed.

```sh
cd Omni
python3 -B verify.py
python3 -B -m unittest -q
```

The verifier rebuilds 108 labels from [nine traces](results/) and checks the [scores](scores.csv), [timeline](timing.csv), [summary](summary.json), [paired differences](paired.json) and [call counts](workload.json). It also checks the separate stop replay. The tests include changed labels, a premature guess, stale actions, missing receipts and edited results.

## Inspect a failure

1. Open [the first streaming trace](results/1-stream.json) and search for clip `6cac3be468e30c94`.
2. The speaker changes from left to right. The predicted key changes from 6 to 7, back to 6 and finally to 7. The first committed key is 7.
3. At 3,200 ms the speaker says “停止” (stop). At 3,760.343 ms the keypad receives **another 7**. The timing table records this as `wrong`. The model had no independent stop detector in this test.

## Reproduction scope

The original synthetic voice recordings are omitted pending redistribution clearance. [Packet activity](fixtures/activity.json) records one bit per 20 ms, sufficient to verify request timing alongside the labels. It cannot reconstruct speech or rerun recognition. If you already hold the original files, `python3 -B verify.py --wav-dir /path/to/fixtures` also checks their hashes, audio format, activity bits and exact silence gaps.

For a new inference run, use [the OpenSkydive research kernel](https://github.com/Nexting-ai/open-skydive/tree/codex/omni-kernel/research/omni) with your own permitted audio. Keep new runs separate from the fixed archive. [MIT license](../LICENSE) applies to the benchmark code. No model weights are included.
