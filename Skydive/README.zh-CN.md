# OpenSkydive 距离 Skydive 还有多远？

[English](README.md) · [OpenAI 发布说明](https://openai.com/index/meet-skydive/) · [桌面版使用指南](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)

**画面一变，Agent 能多快点对？你边说边改，它能把任务做完吗？** OpenAI 公开测了视觉反应和桌面任务。我们还检查了语音、改口和停止。两款客户端还没有同场对跑。官方演示的 178 毫秒从画面变化算起，我们的 170 毫秒目标从说完话算起，不能直接比较。

在仓库根目录用 Python 3.11 以上版本运行。只用标准库，离线读取本地记录并校验 Omni 存档，不启动客户端，不占用桌面。

```sh
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json
python3 -B -m unittest discover -s Skydive
```

## 官方测了什么

[OpenAI 发布说明](https://openai.com/index/meet-skydive/)以 GPT-6.1 Terra Fast 的 ChatGPT computer use 为基线，报告 Skydive Default 和 Fastest 对屏幕新信息的反应分别快约 17 倍和 26 倍。下表前两列数字来自[蓝块演示原片](https://player.vimeo.com/video/1255220650?h=bb4965e9e1)的片尾，后两列从每秒 60 帧的[画面变化记录](../Product/latency/visible.csv)复算。

| 客户端 | 60 秒命中 | 片尾平均反应 | 视频换块次数 | 平均换块间隔 |
| --- | ---: | ---: | ---: | ---: |
| ChatGPT computer use | 12 | 4,656 ms | 12 | 4,659.72 ms |
| Skydive Default | 210 | 276 ms | 210 | 284.68 ms |
| Skydive Fastest | 322 | 178 ms | 322 | 186.18 ms |

脚本核对初始位置、帧顺序、换块和总数。从第零帧到最后一次换块包含重绘与视频采样，第一块可能在拍摄前就出现了。片尾数字由人工抄录。仅靠视频无法还原点击时刻、错点数或语音延迟。[逐帧检测器](../Product/video_grid.py)

**已有 Agent 跑得怎样？** [历史虚拟测试板](../Product/latency/README.md)中，Codex 一分钟命中 5 次、点偏 5 次，Claude Code 命中 5 次、点偏 0 次。两者都通过工具逐张取 PNG，完成了 Fastest 序列的前五个目标。计时从首图就绪开始，后续从上次命中算起，含重绘和重试。脚本核对每次尝试时应出现的格子，保留最后未完成的时间。原记录只有目标位置和判定结果，无法独立复原落点。两端各一轮，使用模拟焦点等待，没有连续桌面视频。

**能把工作做完吗？** OpenAI 在 OSWorld 2.1 上报告[准确性相近时，每题约从 11 分钟降至 2 分钟](https://openai.com/index/meet-skydive/)。本仓库这项为 `null`。正式对跑要锁定 [2.1 环境](https://github.com/xlang-ai/OSWorld-V2/releases/tag/osworld-v2.1)，逐题重置，沿用上游裁判。以全部尝试为分母报成功率，按成败分别报告用时，保留超时和副作用。[本地 24 道文件题](../Skydive-v2/README.md)只做回归。

## 保持 Claude Code 或 Codex 连接，后面还得等多久？

[四句顺序测试](../Product/direct-realtime/README.md)每条路径测三次。每次都用同一进程和临时会话处理四句合成中文，使用本机听写和虚拟操作板。两个客户端每句收到转写文字和同一张 JPEG。本机固定语法预先知道四种说法和布局。三条路径均答对 12/12。表中是最后一个有效语音包送达至正确命中的中位数，单位为毫秒。

| 每句由谁决定 | 第 2 句 | 第 3 句 | 第 4 句 | 后三句 170 ms 内命中 | 实际静音中位数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Claude Code · claude-opus-5-5 | 1,622 | 1,651 | 1,748 | 0/9 | 1,979 |
| Codex · gpt-6.3-astra | 2,543 | 3,573 | 2,850 | 0/9 | 4,021 |
| 本机固定语法 | 91 | 93 | 90 | 9/9 | 803 |

**800 毫秒是静音下限。** 上一条点中后才开始下一句。后三句从发请求到收到完整决定的中位数分别为 Claude Code 1,191 毫秒、Codex 2,463 毫秒，包含客户端和网络开销。[原始事件](../Product/direct-realtime/results/spoken/)无法拆出模型纯计算时间。

[另一组复选框实验](../Product/overlap-trials/README.md)每个客户端测五条会话。模型在第一句指定可操作的控件，Claude Code 首句中位数 5.01 秒，Codex 为 16.98 秒。此后每段预留 800 毫秒静音，不等上一句命中就按节奏继续播放。本机把至少 60 毫秒模拟首帧等待与听写并行，依据已核验的策略直接操作。第二、三、四句命中中位数分别为 **Claude Code 策略 142.2 / 140.3 / 143.7 毫秒，Codex 策略 140.9 / 142.2 / 140.5 毫秒**。30/30 在 170 毫秒内命中，含核验的整轮完成有 24/30 达标。这组使用不同任务和模型配置，只能说明预先选定的控件能多快执行。

[另测自然改口](../Product/strategy-interrupt/README.md)时，停顿 250 或 400 毫秒后改口，四次都已点下原目标。撤销后再命中新目标，四次均超过 170 毫秒。

## 持续控制还差在哪

[Omni 存档](../Omni/README.zh-CN.md)把同一段合成中文指令重复三次。Qwen2.5-Omni-7B 持续接收音频和画面，句间隔 800 毫秒。第二、三、四句从标注语音结束到虚拟按键生效并通过读回核验，用时中位数分别为 **130.1、130.5、119.9 毫秒**。9 次在说完前都出现过正确候选，提前按键 0 次。模型仍可能改主意。

- 只在中间帧出现的目标答对 6/6，改口成功 3/3，旧按键执行 0 次。
- **语音停止失败 3/3**，每次多按一个键。单独回放的本机拦截器不能证明在线停止可靠。
- [官方 Skydive 可以在话没说完时开始工作](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows)。需要分别验收说完前的可逆操作、改口后残留的旧操作和意外编辑。移动鼠标或打字可能暂停，停手后可能恢复。应单独记录接管后的残余动作和恢复情况，另测用 Stop 结束任务。真实键鼠接管和官方语音延迟仍未测量。

## 用两份独立观察记录对跑

```sh
python3 -B Skydive/report.py --pair official.json candidate.json --json
```

这个可选评分器复现视觉任务，只校验记录结构和一致性，无法认证客户端身份。用隔离桌面、16×16 格子、相同指令和显示环境，仅向客户端提供画面。每对轮换先后顺序，单列准备耗时。由测试板在同一单调时钟记录每次显示和点击。种子、后续目标、坐标和日志都留在裁判端。失败记录同样保留。详见[采集协议](../Skydive-v2/protocol.md)。

每个文件是一个 JSON 对象，仅含下列字段。

| 字段 | 要求 |
| --- | --- |
| `pair_id`、`host` | 两端一致。配对唯一编号、匿名化的主机与系统、显示、缩放、网络配置字符串 |
| `board_sha256`、`prompt_sha256`、`seed` | 两端一致，各为 64 位小写十六进制。前两项分别对裁判构建产物、原样 UTF-8 指令取摘要。每对使用新的私密种子。 |
| `client`、`build`、`model_speed`、`action_speed` | 非空字符串。第一份填写 `Skydive`、版本、模型档 Default 或 Fastest、动作档 Deliberate、Balanced 或 Fast。第二份填待测客户端、版本和模型、两项设置。 |
| `setup_ms` | 请求启动至首个目标出现前就绪的非负整数毫秒 |
| `events` | 按时间排列的 `[微秒, 事件, 格子]` 数组。首条 `[0,"show",格子]`，末条 `[60000000,"end",null]`。整数时间严格递增。 |

裁判端调用 [pair.cells(seed)](pair.py)。用种子和从零开始的十进制序号拼成 ASCII 字符串 `seed:index`，取 SHA-256 首字节，跳过连续重复值。按行编号 0–255。真正显示时记 `show`，点击按实际落点记 `click`，板外填 −1。错点不换目标、不重置时钟。只有命中才能换块。报告命中、错点、重绘期点击、无目标时长、未完成目标等待时间、首次命中、已完成目标均值和按排序取位的 P95。零命中时延迟为空。单测生成的样例不会写入报告。
