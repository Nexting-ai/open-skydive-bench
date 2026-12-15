# 连续语音与改口回归

测试用户说「勾选日报，不对，改成月报」时，系统是否只勾选月报。另测「取消勾选」是否误关麦、同音词是否命中正确控件，以及分开说两句时能否逐一执行。

## 0.8.7 回放结果

2026-12-15 在 [OpenSkydive b681aa6](https://github.com/Nexting-ai/open-skydive/commit/b681aa6f6fa6403d4668646a8b72bec754c46894) 上，20 次合成语音回放有 17 次完整通过。四次「勾选日报，不对，改成月报」都只点了月报，核验成功。停顿 700 毫秒的「取消勾选日报」保留了否定词。c3、c5、c7 把「周报」识别为「周宝」或「周保」，没有匹配的控件，三次均未点击，按失败计。面板事先已绑定，测试没有覆盖匹配失败后转交模型的行为。

[事件记录](samples/events.txt)（移除行尾空格） · [逐题成绩](samples/results.csv) · [音频摘要](samples/audio.sha256) · [构建输入摘要](samples/source.sha256)

在仓库根目录执行 `python3 -B Product/voice-revisions/judge.py Product/voice-revisions/samples/events.txt` 即可复算。此样例应输出 17/20，退出码为 1。

## 真实会话与本地操作分开测

[候选版本的真实会话记录](sessions/live-final/sanitized/README.md)和[前一次记录](sessions/live/sanitized/README.md)分别保留，每组每批各一次。候选版本的 Claude Code 和 Codex 在首句分别用了 4,945 和 21,992 毫秒才点击正确控件。之后的三句由本地复用已绑定的控件，话尾到首次正确点击的中位数分别为 399 和 403 毫秒。三句连续说、无需点击的另一项试验中，Codex 在改口话尾约 10,304 毫秒后答对。Claude Code 在约 1,330 毫秒后提到了两个正确名称，因多出七个字符未通过严格评分。两个试验都使用真实的已恢复会话和合成语音，客户端接收转写文字。没有同条件官方 Skydive 结果。

下面的回放只检查语音分段和本地操作，另有[收到明确取消信号后的 27 项设备测试](../verified-plan/README.md)。三类测试的计时起点不同。

## 运行

在 macOS 26 以上使用 Swift 6.2、Python 3、已安装的 Tingting 语音与中文本机听写资源。在 Benchmark 仓库根目录运行以下命令，`OPENSKY_SOURCE` 指向 OpenSkydive 源码。

```sh
export OPENSKY_SOURCE="../open-skydive"
export OPENSKY_BENCH_ROOT="${TMPDIR:-/tmp}"
./Product/voice-revisions/run
python3 -B -m unittest discover -s Product/voice-revisions
```

脚本把源码复制到独立临时目录，替换应用入口，按麦克风速度回放合成录音。全程不打开麦克风、窗口、屏幕共享或真实客户端，不发送系统点击。结果目录包含构建输入摘要 `source.sha256`、音频摘要 `audio.sha256`、原始事件 `events.log` 和逐题成绩 `results.csv`。任一题失败或证据缺失，命令以非零状态退出。可以用 `python3 -B Product/voice-revisions/judge.py /path/to/events.log` 重新计分。

## 20 次回放

[录音及预期结果](fixtures.py)使用每分钟 178 词的 Tingting，转成 24 kHz 单声道 PCM16，开头和结尾各加 1 秒静音。每题启动独立听写器，题内始终使用同一听写器。c10 的四次回放复用相同音频。

| 题目 | 说话方式 | 核对内容 |
| --- | --- | --- |
| c1、c2 | 勾选每日新闻、取消勾选天气预报 | 新闻面板的操作方向和目标 |
| c3、c4 | 取消勾选周报、取消勾选日报和月报 | 保留完整动词，逐项命中 |
| c5–c8 | 在「取消」和「勾选周报」之间停 120、240、350、500 毫秒 | 不把半句当作关麦指令 |
| c9、cancel、stop | 停止、取消、停 | 单独说出时结束，不触发任何输入 |
| c10 × 4 | 勾选日报，停 400 毫秒，再说「不对，改成月报」 | 识别到第二次发声，仅产生一条完整修正后的定稿，零日报点击，月报核验成功 |
| daily、monthly、negative | 分别勾选日报、勾选月报、取消勾选年报 | 不能靠屏蔽操作通过测试 |
| pair | 勾选日报，停 1000 毫秒，再勾选月报 | 两句各自执行并核验 |
| long | 在「取消」和「勾选日报」之间停 700 毫秒 | 额外压力测试，若系统已把「取消」定稿成独立停止则记失败 |

## 如何读成绩

[回放入口](Probe.swift)使用产品的 `Dictation.replay`、`VoiceAgent.canIndex`、`VoiceBindings` 及 [PolicyBoard](../PolicyBoard.swift) 的虚拟输入设备。测试预先绑定面板上的可用控件，直接向设备提交本地匹配的操作，发声、部分听写和停止回调负责取消在途任务。没有匹配的指令记失败。这里没有测量模型理解、真实会话中断、桌面授权或官方 Skydive 的速度。

[评分器](judge.py)按原始坐标和每次点击后的行移动独立推算命中的项目。已勾选面板的三次初始化点击发生在 `begin` 之前，不计入成绩。每条记录分别报告：

- `grouped` 表示可执行定稿数、较早定稿数与停止次数符合预期。`verb` 与 `target` 分开检查动词和内容，仅忽略指定标点与空格。「周宝」「周保」均不能替代「周报」。
- `valid_hits` 与 `expected_hits` 是正确命中数和应有命中数。即使最后状态正确，额外点击、错误顺序或缺失核验也会失败。
- `stale_hits` 是 c10 点击日报的总次数，`stale_after_second` 单列第二次检测到发声之后的次数。检测时间取自产品的语音活动回调，晚于音频实际起点。缺少第二次检测时该列留空，该题失败。
- `passed` 需要同时满足识别、顺序、目标、设备状态和回执检查。不同版本的系统听写可能给出不同结果，错误样本保留在分母里。
