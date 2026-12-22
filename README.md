# OpenSkydive Bench

**Can one model listen, look at a changing screen and revise the action it is about to take?** We study this part of the [Skydive](https://openai.com/index/meet-skydive/) experience. Only actions selected by the model from raw audio and images qualify for this report.

[简体中文](README.zh-CN.md) · [Scoring protocol](Skydive/) · [Trace walkthrough](Omni/REPORT.md) · [Inference kernel](https://github.com/Nexting-ai/open-skydive/tree/v0.9.1/research/omni)

## What changed and where the time went

One H200, one frozen Qwen2.5-Omni-7B checkpoint, identical Mandarin clips and images. We changed when the model runs. The whole-audio path waits for six quiet packets. The streaming path updates predictions as speech arrives and starts its final prediction on the first quiet packet. Both paths wait for the same confirmation before pressing a key.

| Median time from labeled speech end to correct virtual key | Command 2 | Command 3 | Command 4 | Within 170 ms |
| --- | ---: | ---: | ---: | ---: |
| Whole audio | 174.2 ms | 173.1 ms | 162.1 ms | 3/9 |
| Streaming audio | 130.1 ms | 130.5 ms | 119.9 ms | 9/9 |

**The median paired saving was 43.6 ms.** The final model call took a median of 43.6 and 41.9 ms respectively. Most of the gain came from computing during the wait for silence. A correct draft appeared before speech ended in 9/9 streaming follow-ups. Early keypresses were 0/9. Cumulative model call time across all tasks grew by a factor of 5.68.

- **Corrections.** Both modes succeeded 3/3. The model revised its choice without pressing the superseded key.
- **Stop.** Both modes succeeded 0/3. Every stop led to an extra keypress. The model's mistakes stay in the score.
- **Changing images.** Both modes got 6/6 middle-frame questions and 12/12 swapped-layout questions right.

One synthetic four-command recording with 800 ms gaps was repeated three times. Model setup took 20.25 seconds and is reported separately. The experiment samples one image per second and restricts actions to digits or a stop code. The 170 ms speech target is our own. Desktop performance, open-ended tasks and a matched Skydive run remain unmeasured.

## Audit the results offline

Use Python 3.11+ and the standard library to verify the six recorded raw-audio runs. No desktop, microphone or model service is accessed.

```sh
git clone --depth 1 --branch v0.2.1 https://github.com/Nexting-ai/open-skydive-bench.git
cd open-skydive-bench
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json > report.json
python3 -B -m unittest discover -s Skydive
```

This rebuilds historical scores. To run fresh inference with new audio, see [self-hosting](https://github.com/Nexting-ai/open-skydive/blob/v0.9.1/research/omni/DEPLOY.md). Archived device, client and safety regression records are excluded from this report.

[MIT](LICENSE) · Independent project, unaffiliated with OpenAI.
