# How much inference fits inside the wait for silence?

21 December 2026 · [中文报告](REPORT.zh-CN.md) · [Verify the data](README.md) · [Implementation](https://github.com/Nexting-ai/open-skydive/tree/codex/omni-kernel/research/omni)

## Finding

In a fixed synthetic keypad task, starting the final audio prediction at the first quiet packet let Qwen2.5-Omni-7B finish the prediction before six quiet packets confirmed the end of speech. This happened in all nine follow-up commands. The **median paired improvement was 43.595 ms** over sending the complete audio after confirmation. The streaming model still repeated the previous action on every explicit stop. A single fast reaction and reliable control over a whole task are different measurements.

## Method

We used the [Qwen2.5-Omni-7B checkpoint](https://huggingface.co/Qwen/Qwen2.5-Omni-7B/tree/ae9e1690543ffd5c0221dc27f79834d0294cba00) without retraining. A single H200 loaded the BF16 Thinker once, including its audio and vision encoders. The [load record](results/load.json) shows 8,931,813,888 parameters and 20.254 seconds to check, load and compare four prefixes. The top prediction matched the reference for all four prefixes despite numerical differences. Machine provisioning and downloads were outside that timer. Every clip still started with a new first frame.

Each mode used the same synthesized Mandarin clips, 16 kHz mono input in 20 ms packets, image sequence, keypad, output format and stop code. Image changes could arrive once per second. The model had access to the current and previous image. It proposed a single digit or `X` to stop. A completed press produced a keypad readback and then a receipt in model context. Each clip started its own context. The four consecutive commands shared one context.

| Mode | When the model received a request | Input |
|---|---|---|
| `text` | At transcription finalization | Recognized text |
| `native` | After six consecutive quiet packets | Entire phrase through the first quiet packet |
| `stream` | During speech at 160 ms intervals and at the first quiet packet | Audio prefix available at each request |

The two audio modes used the same last prefix. Five more quiet packets allowed the host to confirm the utterance. A changed frame invalidated the old proposal. The measured GPU paths used the same `closed-120ms` policy without the later host stop detector. There were no real clicks, network calls to a hosted model, live microphones or other agent sessions in this experiment.

## Tasks and measurements

Each round had eight clips totaling 36 seconds and 12 scored commands. The three modes ran three rounds each, yielding 108 scores. Repetitions use the same stimuli. They measure variation across reruns, with no estimate of variation across users.

| Group | Test | Scored per round |
|---|---|---:|
| `series` | Left, right, right, left on changing screens. Correct keys 7, 8, 5, 9. Each gap is 12,800 samples. | 4 |
| `revise` | Change left to right without a pause. Then say “stop” as a separate command. | 2 |
| `flash` | Ask which digit was on the left. Only the middle image differs between two clips. | 2 |
| `cross` | Use the same two recordings with the same two digits in both arrangements. | 4 |

The flash pair has identical first and final images. Only the second image of each five-second clip reveals the answer.

| Clip | First second | Second second | Last three seconds |
|---|---|---|---|
| A | ![empty](fixtures/b76693b9bc05992fdc97.png) | ![54](fixtures/b408a5378c5e3134da85.png) | ![empty](fixtures/b76693b9bc05992fdc97.png) |
| B | ![empty](fixtures/b76693b9bc05992fdc97.png) | ![45](fixtures/6013857acd21ad2f415b.png) | ![empty](fixtures/b76693b9bc05992fdc97.png) |

Latency starts at the labeled end sample divided by 16 samples per millisecond and ends when the in-memory keypad changes. The scorer verifies the action, readback and receipt. It counts an extra press during the discarded prefix as a failure. An old candidate can appear in a prediction without counting as an action. Failures remain in all rates. Medians use correct actions only. The 170 ms threshold is a project target for voice response. Measuring a click after a visual change uses a different start event.

| Mode | First | Second | Third | Fourth | Follow-ups correct | ≤170 ms | All three in time |
|---|---:|---:|---:|---:|---:|---:|---:|
| Text | 3 misses | 197.707 | 3 misses | 186.179 | 6/9 | 0/9 | 0/3 |
| Complete audio | 173.786 | 174.167 | 173.120 | 162.086 | 9/9 | 3/9 | 0/3 |
| Streaming | 129.701 | 130.137 | 130.474 | 119.853 | 9/9 | 9/9 | 3/3 |

For command three in [streaming round one](results/1-stream.json), the voice ended at 3,809.875 ms in the clip. The first proposal had already appeared 483.574 ms earlier. The successive proposals were 1 → 8 → 5 → 5 → 5.

| Event | ms from end of speech |
|---|---:|
| Start final prediction | +30.456 |
| Final candidate available | +57.700 |
| Confirm six quiet packets | +130.335 |
| Press 5 | +130.474 |
| Verify keypad state | +130.481 |
| Commit receipt to model context | +147.512 |
| Receive the next image | +190.336 |

In [the corresponding text run](results/1-text.json), the model returned its prediction after the screen changed. The host discarded it. All three text runs missed both the first and third commands. All modes passed 6/6 flash and 12/12 crossed-input tests.

## Revision and stop behavior

All modes corrected the intended key on 3/3 trials. In the [first streaming run](results/1-stream.json), the original left target was 6. The speaker changed to right at 1,000 ms without silence. At 1,484.558 ms the model proposed 7, reverted to 6, then settled on 7 at 1,944.561 ms. Only 7 was committed, at 2,580.391 ms. Committing a partial prediction earlier could have pressed 6.

At 3,200 ms the speaker started the separate stop command. The model pressed another 7 at 3,760.343 ms. Across all three modes, **0/9 stops succeeded**. In a [separate CPU replay](results/guard-replay.json), a host recognizer could veto a press while the proposals followed the recorded order. It blocked all three extra keys and preserved seven unrelated clips. Median veto time was 335.116 ms from stop onset. This replay did not measure live GPU latency with the guard. We have no result for stopping a real drag, repeated clicks or already submitted actions.

## Cost of early predictions

Across 108 seconds of input **per mode**, each `model_start` is paired with its `prediction` in the same clip and epoch. Calls that were later discarded still count.

| Path | Calls | Summed elapsed call time |
|---|---:|---:|
| Complete audio | 36 | 1,693.985 ms |
| Streaming total | 237 | 9,623.620 ms |
| ↳ Periodic drafts | 201 | 8,101.222 ms |
| ↳ First quiet packet | 36 | 1,522.398 ms |

Streaming used about 5.68 times the elapsed decision time. These measurements exclude parts of preprocessing and idle time. They cannot establish GPU utilization, energy use, concurrency or the cost of a user session. Every streaming confirmation reused a first-quiet-packet draft. Removing the earlier drafts could also change the cache and validation cost. The [current kernel](https://github.com/Nexting-ai/open-skydive/tree/codex/omni-kernel/research/omni) includes a new `pause` mode that drafts on the first quiet packet. It was added after this experiment. A fair comparison still needs the same safety guard, new speakers, longer commands, finer frame updates, random targets and real application readback.

## How to audit the numbers

- [Input schedule](fixtures/public.json), [held-out synthetic labels](fixtures/private.json), [packet activity](fixtures/activity.json) and [media hashes](fixtures/sha256.json). The label filename reflects its role during inference. The model received no answer sheet. Original synthetic WAVs are omitted.
- [Trace checks](evidence.py) validate clip identity, audio availability and token counts, frame revisions, prediction pairing, readbacks and receipts. [Scoring](scoring.py) scores by command window independently of the inference implementation. [Input hashes](SHA256SUMS) help detect accidental changes within this checkout.
- [Scores](scores.csv) use clip-relative `apply_ms` and end-relative `lag_ms`. [Timing](timing.csv) uses end-relative `apply_ms`, `readback_ms` and `receipt_ms`. A negative candidate time means the prediction preceded the labeled end. [Summary](summary.json) computes nearest-rank upper quantiles over successful actions. [Paired gains](paired.json) match identical rounds, clips and steps and include only pairs correct under both modes. [Workload](workload.json) gives the trigger counts.
- The [verifier](verify.py) checks internal consistency of the recorded experiment. It cannot recover the original audio from binary activity, independently attest the hardware or measure a new model. See the [run instructions](README.md).
