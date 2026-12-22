# OpenSkydive Bench

**给自己的 Agent 加上电脑操作能力，距离 [Skydive](https://openai.com/index/meet-skydive/) 还有多远？** 屏幕上刚出现的目标，它能多快点对？换到真实软件里，它能把工作做完吗？你中途改口，它能跟得上吗？这三个问题分开测，才能看出哪些地方已经够快，哪些还得等模型。

[English](README.md) · [Skydive 对标结果和评测协议](Skydive/README.zh-CN.md) · [给自己的 Agent 接入 OpenSkydive](https://github.com/Nexting-ai/open-skydive/blob/v0.9.0/docs/integrate.zh-CN.md) · [历次实验](ARCHIVE.md)

## 先看 Skydive 对标结果

| 要测什么 | OpenAI 公开了什么 | 我们测到了什么 |
| --- | --- | --- |
| 画面变化后点对新目标 | [一分钟蓝块演示](https://player.vimeo.com/video/1255220650?h=bb4965e9e1)里，Default 命中 210 次，平均 276 毫秒。Fastest 命中 322 次，平均 178 毫秒。 | [相同目标顺序回放](Product/latency/README.md)中，Codex 命中 5 次、点偏 5 次。Claude Code 命中 5 次、点偏 0 次。各跑一轮，使用虚拟测试板和逐张截图。 |
| 在真实软件完成整项工作 | [OSWorld 2.1](https://openai.com/index/meet-skydive/) 同时考查成功率与用时。官方报告在准确性相近时，每题耗时从约 11 分钟降到约 2 分钟。 | **尚无同条件 OSWorld 成绩。** [24 道文件题](Skydive-v2/README.md)用来做回归，[浏览器测试](Product/interaction/README.md)核对真实编辑和点击事件。 |
| 一边操作一边听指挥 | [Skydive 能在用户说完前开始行动](https://learn.chatgpt.com/docs/features/skydive)，还可以改口、接管和停止。 | 已有[语音改口记录](Product/voice-revisions/README.md)和[打断浏览器任务的记录](Product/interaction/README.md)。真人接管和官方语音延迟仍缺实测。 |

官方使用连续视频，历史回放用工具逐张返回 PNG。[逐帧核对](Skydive/README.zh-CN.md)将演示片尾成绩与画面重绘间隔分开记录。两边还没有在同一台机器上按同一协议对跑，无法计算速度倍数。

## 在本地复算报告

只需 Python 3.11 以上版本和标准库，无需 GPU、账号、麦克风或屏幕。下载仓库后可离线运行。

```sh
git clone --depth 1 --branch v0.2.0 https://github.com/Nexting-ai/open-skydive-bench.git
cd open-skydive-bench
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json > report.json
```

命令核验已有记录并重新计分，不会启动官方客户端或重新调用模型。未测的项目保留为 `null`。[查看证据和评分规则](Skydive/README.zh-CN.md)

## 为什么有些语音测试看起来更快

**178 毫秒**是 Skydive Fastest 演示中新目标出现到点击的平均时间。**170 毫秒**是我们自己定的语音目标，从说完话算到第一次正确操作。下表取各组第二、三、四句的中位数，单位为毫秒。各组均使用中文合成语音和虚拟操作设备。

| 谁决定这一步 | 第二句 | 第三句 | 第四句 | 170 毫秒内做对 |
| --- | ---: | ---: | ---: | ---: |
| [Claude Code 每句重新看图](Product/direct-realtime/README.md) | 1,622 | 1,651 | 1,748 | 0/9 |
| [Codex 每句重新看图](Product/direct-realtime/README.md) | 2,543 | 3,573 | 2,850 | 0/9 |
| [Claude Code 提前标记控件，Mac 复核](Product/overlap-trials/README.md) | 142 | 140 | 144 | 15/15 |
| [Codex 提前标记控件，Mac 复核](Product/overlap-trials/README.md) | 141 | 142 | 141 | 15/15 |
| [Qwen2.5-Omni-7B 流式虚拟键盘](Omni/REPORT.zh-CN.md) | 130 | 130 | 120 | 9/9 |

- **逐句决策**等上一句命中且至少静音 800 毫秒才播下一句。保持同一条连接后，模型看图决策和调用工具仍需数秒。
- **提前标记**在准备好后按固定 800 毫秒间隔播报。Agent 先标记一组复选框，Mac 就地核验并点击。如果把核验和收尾也算进去，达标的是 24/30。各组任务、模型和语音节奏都有差异。
- **改口暴露了限制。** 停顿 250 或 400 毫秒再改口时，[四次测试](Product/strategy-interrupt/README.md)都已经点下原目标。撤回旧点击后再点对新目标，四次都超过了 170 毫秒。
- **Omni** 用一张 H200 将同一段语音跑了三遍。9 次后续口令在话没说完时都出现过正确候选，实际提前按键 0 次。改口成功 3/3，**单独说停止失败 3/3**。新增的停止保护只做了单独回放。[复算全部 108 项评分](Omni/README.zh-CN.md)

## 测自己的 Agent

1. [同场视觉对照](Skydive/README.zh-CN.md)。用隔离桌面分别采集 Skydive 和你的 Agent 在相同任务上的记录。每对使用新的隐藏目标序列。执行 `python3 -B Skydive/report.py --pair official.json candidate.json` 核对时间和配对条件。客户端身份由采集者提供。
2. [接入评测适配器](Skydive-v2/adapters.md)。先跑[配对样例](ARCHIVE.md#run-a-paired-check)，再接模型。分别保留准备时间、错点、没完成的目标、重试和超时。
3. [核对交互细节](Skydive-v2/acceptance.csv)。请它指一下哪里能改图例，先别编辑。再请它改图表，执行时补充图例位置，重新打开检查保存结果。把手动接管和按停止分开测。[官方操作说明](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)

[历次实验](ARCHIVE.md) · [测量协议](Skydive-v2/protocol.md) · [MIT 许可](LICENSE) · 独立开源项目，与 OpenAI 无隶属关系。
