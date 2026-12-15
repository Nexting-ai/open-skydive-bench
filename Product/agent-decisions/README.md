# 让 Agent 自己选落点，需要多久？

2026-12-15 · [OpenSkydive 750bf4a](https://github.com/Nexting-ai/open-skydive/tree/750bf4a580a216ee6edba318fdf0c5d1083801cc) · macOS 27.0.1 arm64 · Codex 0.169.0 和 Claude Code 2.1.326

每个条件各跑一次，先在空目录建立专用会话，收到简短回复后退出，再通过产品的会话选择逻辑重连。两种模式使用同一个发布配置构建。测试使用真实客户端和账号，设备、输入和声音由测试程序提供。测试未录屏、开麦或移动系统鼠标。两种模式和客户端有并发运行，网络和服务负载可能影响结果。

**默认**保留客户端推理设置。**快速**调整工具调用说明，要求直接看图操作、每次一个动作。Codex 检查模型能力后请求低推理量，并在图外加百分比刻度。专用测试会话记录确认模型为 `gpt-6.1-sol`，快速组为 `low`。Claude Code 使用 `--effort low` 和原图。选项默认关闭，新连接生效。每次看图和选点都由原会话处理，没有额外语言模型、颜色检测器或本机坐标建议。

## 连续视觉操作

下表单位为毫秒。首图等待从已连接会话提交文字指令到第一张图片准备好。60 秒从首图开始，正确后才换图。平均值为末次正确命中的时间除以命中数，含重试和 30 毫秒模拟焦点等待。结尾未完成的目标不进入均值，对它的错点仍计入点击总数。相对时间、当时的目标格和结果见每行链接。

| 任务 | 客户端 | 模式 | 首图等待 | 首图到首次命中 | 平均每个已完成目标 | 60 秒命中 / 点击 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 蓝块 | Codex | [默认](stock-codex.csv) | 20,074 | 6,169 | 12,566 | 2 / 9 |
| 蓝块 | Codex | [快速](tuned-codex.csv) | 15,293 | 5,561 | 6,339 | 9 / 10 |
| 蓝块 | Claude Code | [默认](stock-claude.csv) | 3,414 | 3,537 | 6,106 | 9 / 9 |
| 蓝块 | Claude Code | [快速](tuned-claude.csv) | 3,977 | 3,538 | 6,400 | 9 / 9 |
| 加号 | Codex | [默认](signsbase-codex.csv) | 20,798 | 5,740 | 9,855 | 6 / 10 |
| 加号 | Codex | [快速](signs-codex.csv) | 15,211 | 6,224 | 14,860 | 4 / 10 |
| 加号 | Claude Code | [默认](signsbase-claude.csv) | 7,761 | 2,557 | 6,647 | 8 / 8 |
| 加号 | Claude Code | [快速](signs-claude.csv) | 3,562 | 3,832 | 6,420 | 9 / 9 |

**蓝块。** 复用 [Skydive Fastest 演示中的格子顺序](../latency/visible.csv)。两组以同一张图开始，进度不同，看到的序列长度也不同。Codex 在默认模式下对第三个目标连续点偏五次，快速组的改善主要来自少点错。Claude Code 没有稳定提速。一次并发对照无法分离推理设置、图片编码、刻度和负载各自的影响。

**加号。** 新序列与演示无关。每张图有三个同样大小的白底黑色按钮（加号、减号、乘号）和一个实心蓝块，只能点击加号。脚本只向模型提供当前图片、一次性画面编号和必要的坐标说明。测试板生成题目并按点击判分。点蓝块和点错按钮都记错。该任务检查相似图标辨认，不能据此推断真实应用中的编辑成功率。

**为什么默认关闭？** 加号任务中 Codex 两组的尝试间隔中位数分别为 5,843 和 5,829 毫秒（含首次等待及错点）。快速组多错两次，导致完成同一目标的平均耗时上升。Claude Code 快速组在两类任务上均未点偏，但蓝块平均耗时上升了 294 毫秒。当前数据不支持“所有 Agent 都变快了”。

**开发期试跑，单独保留。** 先试低推理量和直接调用工具，[Codex](pilot-codex.csv) 蓝块 5/10，[Claude Code](pilot-claude.csv) 10/10。一次旧的 Claude 测试会话重连未通过空闲检查，未出图，改用新的专用会话。随后两端都加刻度，[Codex](guide-codex.csv) 9/10，[Claude Code](guide-claude.csv) 3/3。这些轮次的会话历史、指令和并发情况不同，仅用于选方案。正式对照中给 Claude Code 保留原图。

**与官方的距离。** [官方演示](https://player.vimeo.com/video/1255220650?h=bb4965e9e1)片尾的蓝块均值为 ChatGPT Computer Use 4,656 毫秒、Skydive Default 276 毫秒、Fastest 178 毫秒。两条快速组约为 Fastest 的 36 倍耗时。[官方说明](https://openai.com/index/meet-skydive/)描述了连续视频和音频输入。这里用 512 × 512 的工具图片逐次往返，Codex 快速组另加四边各 32 像素的刻度并转为 JPEG。官方客户端没有在这台机器上同场运行。178 毫秒衡量运行中的视觉反应，无法推出语音首击速度。详见[逐帧核对](../latency/README.md)。

## 语音和改口

按实时速度回放 Tingting185 合成语音，经产品的本机听写后交给会话。先说“连续点击蓝色方块”，第一次点中后马上改为“点击红色方块”。两次都要求模型通过虚拟工具看图操作。语音组没有使用本机目标识别，也没有往客户端传原始音频。每组只测一条，另有[上个版本的六条样本](../live-results/README.md)。

| 客户端 | 模式 | 说完到首次命中 | 改口开始到发出取消 | 改口开始到确认取消 | 改口说完到命中红块 | 改口后多点蓝块 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Codex | [默认](stock-voice.csv) | 21,893 | 608 | 1,452 | 10,579 | 0 |
| Codex | [快速](quick-voice.csv) | 24,631 | 798 | 1,452 | 14,587 | 0 |
| Claude Code | [默认](stock-voice.csv) | 13,106 | 783 | 1,451 | 4,294 | 0 |
| Claude Code | [快速](quick-voice.csv) | 11,640 | 1,260 | 1,451 | 10,233 | 0 |

以语音样本清单中的分块末尾为起点，单位为毫秒，不含重连。测试在虚拟设备里进行，未授权真实桌面，因此产品在听写有结果后才中断这条模型任务。取消确认表示客户端已响应中断。只在首击后插话，无法证明点击已在途时也能拦住。

这一轮快速模式下，Claude Code 首次命中提早约 1.47 秒，Codex 晚约 2.74 秒。两端改口后命中红块都比默认慢。快速组听写稳定用时为 Codex 588 毫秒、Claude Code 641 毫秒。分别到第 19,054 和 9,285 毫秒才收到首次打开测试板的工具请求。即使听写瞬间完成，首次取图和后续看图决策的等待仍占大头。

## 复测

使用匹配的产品源码、macOS 26 以上和 Swift 6。每次模型测试都会使用账号额度并写入会话历史。为每一组准备独立、空闲、没有私人上下文的专用会话。将 `TEST_PROJECT` 和 `TEST_ID` 设为它的工作目录及编号。一次只选一条模型命令，切换条件前更换会话。把 `codex` 换成 `claude` 可测 Claude Code。语音样本准备方法见[语音回放](../latency/README.md#如何复测)。

```sh
export OPENSKY_SOURCE=/path/to/open-skydive
./check-product --build-live > "$TEST_PROJECT/build.log"
PROBE="$(tail -1 "$TEST_PROJECT/build.log")"
export OPENSKY_BENCH_QUICK=1  # 0 为默认模式
python3 -B Product/model_grid.py "$PROBE" codex "$TEST_PROJECT" --session "$TEST_ID" --use-account --symbols
python3 -B Product/latency_score.py model "$TEST_PROJECT/symbols"
# 蓝块组去掉 --symbols，评分目录改为 visual-grid
# 另一个目录中的语音组，TEST_PROJECT 为 VOICE_ROOT/codex
python3 -B Product/live_cases.py "$PROBE" codex "$TEST_PROJECT" "$OPENSKY_VOICE_SAMPLES" --session "$TEST_ID" --use-account --cases Tingting185
python3 -B Product/live_score.py "$VOICE_ROOT"
```

只运行离线判分测试可用 `python3 -B -m unittest discover -s Product`。不需要访问账号。公开记录仅保留测试条件、结果及相对时间。
