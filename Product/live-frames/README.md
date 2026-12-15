# 首图随指令发送、改口和连续操作

2026-12-15 · macOS 27.0.1 arm64 · [OpenSkydive fbcbd97](https://github.com/Nexting-ai/open-skydive/tree/fbcbd9743528f02c1fb555152a3d5a0f6fecd4c5) · Codex 0.169.0 / Claude Code 2.1.326

**两边都能看一张图，一次规划三次独立点击。每次需要重新判断时仍要等数秒。** 在同轮语音对照里，随指令附图减少了等待首次工具取图的开销。另一轮 Codex 说完到命中仍超过 21 秒。样本量不足以推断日常速度。

每个条件都先在独立空目录建立专用测试聊天，退出后经产品的选择和校验逻辑恢复同一会话。需要真实账号，有并发负载。视觉板和输入是合成的。客户端获得图片、指令、画面 ID 和工具说明，所有落点都由客户端决定。没有第二个模型、自动找色或位置提示。Codex 图片边缘有通用坐标刻度。

## 1. 语音首击和改口

合成样本 Tingting185，经产品的本地听写后发送文字，连续点蓝块，第一次点中后马上改口点红块。两组都开启快速模式。对照组先由客户端请求画面，附图组直接送入图片。使用同一版测试程序的并行对照各一轮，另保留早先的附图试跑。单位为毫秒。

| 客户端 | 条件 | 说完到命中蓝块 | 改口开始到请求取消 | 观察到取消完成 | 改口说完到命中红块 | 多点旧目标 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Claude Code | [先请求](control.csv) | 10,933 | 1,021 | 1,450 | 13,315 | 0 |
| Claude Code | [直接附图](voice2.csv) | 6,514 | 75 | 659 | 5,516 | 0 |
| Codex | [先请求](control.csv) | 21,241 | 1,261 | 1,450 | 13,355 | 0 |
| Codex | [直接附图](voice2.csv) | 13,851 | 78 | 952 | 12,181 | 0 |
| Claude Code | [早期试跑](voice.csv) | 4,285 | 79 | 948 | 4,623 | 0 |
| Codex | [早期试跑](voice.csv) | 21,402 | 73 | 1,125 | 21,439 | 0 |

起点为清单标注的语音分块结束时刻，不含连接时间。对照组首次取图请求分别在说完后 8,741 和 14,512 毫秒到达。附图组省去了这个请求。改口时，附图组在语音活动检测处触发打断。对照组没有授权真实桌面，按原先逻辑等到出现转写再打断。确认时间按回放程序观察到客户端响应时记录。零多点仅覆盖首击后插话的情况。

测试注入合成首图，复用生产版图片编码、会话消息和取消逻辑。没有在真实应用上录屏、开麦或操作鼠标。首图由测试夹具明确指定，跳过桌面意图判断、系统授权、实际屏幕采集和前台焦点检查。这些环节的真实开销不在表内。真实桌面上的简单固定口令还可能走本机路径，本组特意要求模型决策。

## 2. 一次判断三个操作

只发一次文字指令和一张图。要求按顺序点加号、减号、乘号，忽略蓝色干扰块。三处目标都可见且固定。两边都只调用了一次操作工具，提交三个坐标。评测板核验一次性 ID 后，把坐标交给生产版 `AgentAccess` 和 `LiveLoop`。独立判分程序按照实际发出的坐标及次序计分。

| 客户端 | 指令到计划到达 | 计划到首次输入 | 第 1 到 2 次间隔 | 第 2 到 3 次间隔 | 正确 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Claude Code](plan-claude.csv) | 10,199 ms | 205 ms | 49.76 ms | 49.73 ms | 3/3 |
| [Codex](plan-codex.csv) | 14,547 ms | 90 ms | 49.45 ms | 51.34 ms | 3/3 |

设备是内存模拟器。首次输入含启动测试进程，每步模拟 30 毫秒焦点等待及 17 毫秒显示刷新，反馈只模拟局部高亮。约 50 毫秒的间隔主要来自这两段设定，只能用来验证后两步没有再次等模型。不能当作实机反应速度。

## 3. 中途换图

[Codex 同一轮换图记录](redirect.csv)。第一张图为深色背景。提交指令约 1,035 毫秒后切换背景并移动按钮，旧的画面编号同时失效。客户端接受 `turn/steer`，仅发出一次点击，命中新加号。换图到命中为 **11,932 毫秒**。本项直接注入一次画面变化，未测实机变化检测。Claude Code 目前在工具返回中接收后续图片，没有进行同等主动追加测试。

## 4. 每次都需要重新看图

每项一次，60 秒从首图准备好算起。均值取最后一次正确命中的时间除以命中数，包含重试。最后未完成的目标不计入均值，其错点计入总数。此时首图已经与指令同时发送，首击包含首轮推理。与[先请求画面的旧计时](../agent-decisions/README.md)相比，首图之前的等待移进了计时窗口。

| 任务 | 客户端 | 首图到首击命中 | 已完成目标平均耗时 | 命中 / 点击 |
| --- | --- | ---: | ---: | ---: |
| 蓝块 | [Codex](tuned-codex.csv) | 19,591 ms | 8,738 ms | 5 / 7 |
| 蓝块 | [Claude Code](tuned-claude.csv) | 8,075 ms | 6,144 ms | 9 / 9 |
| 加号 | [Codex](signs-codex.csv) | 22,722 ms | 14,945 ms | 3 / 7 |
| 加号 | [Claude Code](signs-claude.csv) | 9,792 ms | 8,071 ms | 7 / 7 |

蓝块按[官方演示的目标顺序](../latency/README.md)重放。[原片](https://player.vimeo.com/video/1255220650?h=bb4965e9e1)显示 Skydive Fastest 视觉均值为 178 毫秒，60 秒命中 322 次。此处的蓝块均值约为其 49 倍和 35 倍。官方成绩来自视频，不是同机同条件测量，也没有官方语音首击数据。不能把连续计划里约 50 毫秒的间隔拿来作这个对比。

## 复测

使用 macOS 26 以上、Swift 6 和匹配的产品源码。模型测试会消耗账号额度并把测试材料写进会话历史。每项使用单独的空闲测试会话，避免混入私人上下文。设置 `CLIENT` 为 codex 或 claude，`TEST_PROJECT` 为创建该会话的本机工作目录，`TEST_ID` 为其 UUID。每次只运行一个任务。

```sh
export OPENSKY_SOURCE=/path/to/open-skydive
./check-product --build-live > "$TEST_PROJECT/build.log"
PROBE="$(tail -1 "$TEST_PROJECT/build.log")"
export OPENSKY_BENCH_QUICK=1 OPENSKY_BENCH_FIRST=1
python3 -B Product/model_grid.py "$PROBE" "$CLIENT" "$TEST_PROJECT" --use-account --session "$TEST_ID" --plan
python3 -B Product/latency_score.py plan "$TEST_PROJECT/plan"
```

| 任务 | 替换 --plan 的参数 | 评分模式 | 结果子目录 |
| --- | --- | --- | --- |
| 同一轮换图，限 Codex | --redirect | redirect | redirect |
| 加号 | --symbols | model | symbols |
| 蓝块 | 省略参数 | model | visual-grid |

音频样本按[回放说明](../latency/README.md#如何复测)准备。使用另一条专用会话，目录为 `$VOICE_ROOT/$CLIENT`。设置 `OPENSKY_BENCH_FIRST=0` 可以运行先请求画面的对照。

```sh
python3 -B Product/live_cases.py "$PROBE" "$CLIENT" "$VOICE_ROOT/$CLIENT" "$OPENSKY_VOICE_SAMPLES" --use-account --session "$TEST_ID" --cases Tingting185
python3 -B Product/live_score.py "$VOICE_ROOT"
```

无需账号的判分和设备回归用 `python3 -B -m unittest discover -s Product`。
