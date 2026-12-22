# Measuring decisions made by the model

[简体中文](README.zh-CN.md) · [Results](../README.md) · [Experiment details](../Omni/REPORT.md) · [Kernel](https://github.com/Nexting-ai/open-skydive/tree/v0.9.1/research/omni)

[Skydive](https://openai.com/index/meet-skydive/) motivates the interaction we want to study. Given the same raw speech and changing images, can the same Qwen2.5-Omni-7B checkpoint act correctly sooner by starting inference earlier?

## Admission rules

- Use the same [checkpoint and hardware](../Omni/results/load.json). Score the three `native` and three `stream` [traces](../Omni/results/) only. Each run has 12 scored items covering follow-ups, a correction, a stop, a transient image and swapped layouts. Input arrives in 20 ms audio packets with one image sampled per second.
- The [verifier](../Omni/evidence.py) checks the input manifest, available audio, frame revisions and model outputs. The applied key must match the prediction for the current revision, with a readback and receipt. An [independent scorer](../Omni/scoring.py) checks the answer afterwards. A correct draft alone earns no credit.
- Only the model selects the key. The host can detect silence, cancel stale proposals and verify action receipts. Results from software choosing an action or supplying a stop decision are ineligible. Both modes produced an extra keypress on all three standalone stops.

## Where the time went

Pair commands 2–4 by clip, repetition and position. One four-command clip with 800 ms gaps runs three times. Setup took 20.254 seconds separately. Latency starts at the annotated speech-end sample and ends when the virtual keypad changes. Compute each interval per observation before taking the median.

| Nine follow-ups | Whole audio | Streaming audio |
| --- | ---: | ---: |
| Speech end to correct key | 173.120 ms | 130.137 ms |
| Last inference start to prediction | 43.580 ms | 41.863 ms |
| Endpoint confirmation to key | 43.760 ms | 0.150 ms |
| Final prediction before confirmation | 0/9 | 9/9 |
| Actual keypress before speech end | 0/9 | 0/9 |
| Correct key within 170 ms | 3/9 | 9/9 |

Subtract streaming latency from whole-audio latency in each pair. The median of those nine differences was **43.595 ms**. All 36 streaming decisions used the prediction triggered by the first quiet packet. The experiment cannot isolate the benefit of earlier predictions every 160 ms during speech. Model calls rose from 36 to 237, with about 5.68 times the cumulative call duration.

Inspect command three in [streaming run 1](../Omni/results/1-stream.json). Relative to speech end, the final prediction began at +30.456 ms. The model returned 5 at +57.700 ms. Silence was confirmed at +130.335 ms, the keypad changed at +130.474 ms and the receipt reached model context at +147.512 ms.

## Recompute from the repository root

```sh
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json
python3 -B -m unittest discover -s Skydive
```

Requires Python 3.11+. Tests cover altered records, substituted keys and mismatched pairs. The original WAV files are not redistributed. Recalculation checks recorded timings and scores without running a model. Synthetic speech, restricted outputs and virtual input cannot establish performance for live speech, desktop tasks or the official client.
