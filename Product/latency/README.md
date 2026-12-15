# 170 毫秒的目标，应该从哪里开始计时？

2026-12-15 · macOS 27.0.1 arm64 · [OpenSkydive 0.8.5 源码](https://github.com/Nexting-ai/open-skydive/tree/v0.8.5)

我们希望给已有 Agent 接上 OpenSkydive 后，用户能像使用 Skydive 一样自然地指挥电脑。为此要分别回答两个问题。用户说完，多久能看到第一次正确操作？任务已经开始后，画面一变，Agent 多快能做对下一步？

**本机短口令实验接近了 170 毫秒，但在用户停顿时会抢点。真实 Agent 看图执行仍需数秒。** 本次只在后台运行。官方数据来自演示视频，未在同一台 Mac 上启动官方客户端对跑，也没有官方说完话到首击的测量值。

## 一、视觉反应 · 60 秒移动蓝块

[OpenAI 的发布说明](https://openai.com/index/meet-skydive/)测量模型看到新信息后做出点击的速度。我们检查了[原片](https://player.vimeo.com/video/1255220650?h=bb4965e9e1)片尾的计数和均值，再用 [逐帧检测器](../video_grid.py) 扫描前 3,600 帧。右侧两列是视频画面发生变化的时间。第一块从第 0 帧开始计时，无法确认录像开始前已显示多久。

| 官方演示 | 片尾命中数 / 检出的换块数 | 片尾平均反应 | 视频首次换块 | 视频平均换块间隔 |
| --- | ---: | ---: | ---: | ---: |
| ChatGPT Computer Use | 12 / 12 | 4,656 ms | 4,467 ms | 4,660 ms |
| Skydive Default | 210 / 210 | 276 ms | 233 ms | 285 ms |
| Skydive Fastest | 322 / 322 | 178 ms | 183 ms | 186 ms |

[逐帧变化记录](visible.csv)包括每组的初始位置。60 fps 的单帧间隔约 16.7 毫秒，视频含重绘和编码，无法推断鼠标按下的精确时间、错误点击数或正在使用哪一种音频输入。178 毫秒是官方给出的视觉均值。我们的语音目标 170 毫秒是独立设定的工程目标。

### 用同一批目标检查真实 Agent

把 Fastest 的起始格和 322 次换块按顺序放入 16 × 16 的虚拟设备。设备只把当前图片和一次性画面 ID 返回给 Agent，没有提供坐标、识别结果或下一张图。每次正确点击后才换块。两条真实的专用会话各收到一条相同的文字任务，重新连接后并行运行。没有用本机颜色识别替它们找答案。

| 真实会话 | 提交指令到准备好首图 | 首图到首个命中 | 每个已完成目标平均耗时 | 60 秒命中 / 点击 | 错点 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Codex 0.169.0](codex.csv) | 14,114 ms | 5,824 ms | 11,908 ms | 5 / 10 | 5 |
| [Claude Code 2.1.326](claude.csv) | 11,751 ms | 11,843 ms | 11,854 ms | 5 / 5 | 0 |

第一张 PNG 准备好返回时启动 60 秒时钟，后续目标从上次正确命中起算，包含重绘、传输、推理、工具调用、模拟的 30 毫秒焦点等待及点偏后重试。到时停止，未完成的下一个目标不进入均值。两组都只完成了相同的前五个目标。只有一轮，历史会话、服务负载、图像尺寸、编码和输入机制均可能影响结果。官方客户端使用连续视频，本次通过工具逐张返回 512 × 512 的合成图片。不能把两组结果解释为同机同条件的模型排名。

### 本机执行器单独测

[固定颜色检测与执行日志](grid.csv)记录了另一组 60 秒测试，575 次命中，平均约 104 毫秒，中位数 113 毫秒。使用仓库原有的伪随机目标序列。测试驱动每次最多执行五下，然后重新提交相同的本机口令。计时从目标生成到模拟命中，包括取帧等待和 30 毫秒焦点等待。没有真实屏幕、模型或语音。该结果仅用于检查本机执行器的性能。

## 二、语音响应 · 说完到点中

使用两种中文合成声音、三档语速，先说“连续点击蓝色方块”，在首次命中后改说“点击红色方块”。按实时速度经过产品的音频过滤、Apple 本机听写、口令解析与执行器。使用合成会话、内存色块和模拟输入。没有真人麦克风、真实应用焦点切换或模型调用。[上一轮接入真实会话的结果](../live-results/README.md)分开保存。

| 分句等待 | 说完到听写稳定 | 说完到命中蓝块 | 改口说完到命中红块 | 完整通过 |
| --- | ---: | ---: | ---: | ---: |
| 发布版本 340 ms | 594 ms | 630 ms | 505 ms | 6/6 |
| 隔离实验 120 ms | 137 ms | 173 ms | 175 ms | 6/6 |

[逐题结果](voice.csv)给出各阶段耗时，上表取中位数。实验组首击范围 155 至 201 毫秒，仅 1/6 在 170 毫秒内。这里按实际 24 kHz 单声道 PCM16 样本数计算语音末尾。之前约 620 毫秒的结果使用 20 毫秒分块的结束时刻。两种口径相差不到一块，调度也有波动。每个组合只测了一次。实验构建只允许无窗口合成会话回放。

### 为什么没有把 120 毫秒设成默认值？

另做[停顿反例](pauses.csv)。把“连续点击蓝色方块”和“点击红色方块”拼在同一段音频里。相邻两句间隔固定为 100、220 或 300 毫秒，第二句模拟用户改口，不再等首次点击后才播放。两种声音分别测试一次。

| 间隔 | 发布版本在第二句前点击 | 实验版在第二句前点击 |
| --- | ---: | ---: |
| 100 ms | 0/2 | 0/2 |
| 220 ms | 0/2 | 2/2 |
| 300 ms | 0/2 | 2/2 |

实验版 4 次抢先点击，比第二句开头早 52 至 141 毫秒。仅凭第一句话，此刻无法区分“已经说完”与“停一下还要改”。这个反例只问是否提前动手。没有观察到蓝块点击也可能意味着整条指令没被识别，不算完成任务。已发出的点击不能靠之后的取消撤回。

下一项优化应在用户说话时提前处理音频并准备候选目标，在提交前核对指令与最新画面。对每个 Agent 都应同时报告音频形式、首次动作、首次正确命中、错点、改口残留和最终结果。仅靠缩短静音等待无法证明任意 Agent 获得了实时语音理解能力。

## 如何复测

在评测仓库根目录运行。使用 macOS 26 以上、Swift 6 和本机中文听写。准备对应版本的 OpenSkydive 源码与空目录。在下方把路径替换为实际值。运行模型组以外的命令不需要模型账号。所有测试板都留在内存。

```sh
export OPENSKY_SOURCE=/path/to/open-skydive
export RUN=/path/to/new-output
mkdir -p "$RUN/stock" "$RUN/fast"
python3 Nexting-Voice/generate.py --reference "$RUN/samples"
export OPENSKY_VOICE_SAMPLES="$RUN/samples"
./check-product --build-live > "$RUN/build"
./check-product --build-pause-probe > "$RUN/experimental"
PROBE="$(tail -1 "$RUN/build")"
FAST="$(tail -1 "$RUN/experimental")"
"$PROBE" --simulate-grid > "$RUN/grid.log"
python3 -B Product/latency_score.py grid "$RUN/grid.log"
BENCH_OUT="$RUN/stock" python3 -B Product/session_cases.py "$PROBE" Nexting-Voice/manifest.json simulate
BENCH_OUT="$RUN/fast" python3 -B Product/session_cases.py "$FAST" Nexting-Voice/manifest.json simulate
python3 -B Product/latency_score.py voice "$RUN" --samples "$RUN/samples"
python3 -B Product/check_pauses.py "$PROBE" "$FAST" "$RUN/samples"
python3 -B -m unittest discover -s Product
```

逐帧复核需要 ffmpeg 和原片的 60 fps 视频源。用 `python3 -B Product/video_grid.py "$VIDEO"` 导出变化记录。检测器检查每个格子的四个内部像素，只接受一个位置明确的蓝块。相同位置连续出现只记一次。视频记录不含模型请求、鼠标事件或语音。

**使用账号的可选测试。** 只在专门为测试新建、已退出且没有私人上下文的真实会话上运行。会发送指令及合成图片，消耗账号额度并写入会话记录。为每个客户端准备独立的会话工作目录和 UUID，输出目录不可复用。可把下例的 codex 换成 claude 并更换工作目录和会话 UUID。

```sh
python3 -B Product/model_grid.py "$PROBE" codex "$TEST_PROJECT" --session "$TEST_ID" --use-account
python3 -B Product/latency_score.py model "$TEST_PROJECT/visual-grid"
```
