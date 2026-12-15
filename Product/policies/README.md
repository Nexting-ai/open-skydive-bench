# 一次决策能否完成会重排的任务？

2026-12-15 · [OpenSkydive 034d777](https://github.com/Nexting-ai/open-skydive/tree/034d7770796cd08823fd4f17664b9a187daa328d) · macOS · 后台模拟设备

**Claude Code 和 Codex 都在一次工具调用内完成了三次正确点击。第一下仍要等几秒。** 本次使用真实账号和专门新建后恢复的会话。每个客户端每种条件只测一次，并发运行，网络和服务端等待都计入。没有接触个人对话、麦克风、真实桌面或系统鼠标。没有同机运行官方 Skydive。

## 用平常的话下指令

> 勾选日报、周报、月报和年报。其他选项不要动。

模型拿到完整的产品工具说明、一张模拟截图和六个可见控件的名称、临时编号、状态。图中用横线表示文字，名称来自控件列表。年报已选，内部报告禁用，自动扣费可点但不应选。每点一项，六行向下移动两格并循环。测试要求模型一次选对操作和目标集合。工具只接受一次 `set_checked`，逐项调用不计通过。

| 会话与记录 | 从发出文字到工具请求 | 到首次正确点击 | 第 2、3 次点击间隔 | 到最终核验 |
| --- | ---: | ---: | ---: | ---: |
| [Claude Code](natural-claude.csv) | 4,061 ms | 4,226 ms | 50 / 50 ms | 4,346 ms |
| [Codex](natural-codex.csv) | 15,308 ms | 15,398 ms | 50 / 50 ms | 15,519 ms |

另有早期的指定工具试跑，明确提示列表会重排，工具仅列出一种操作。[Claude Code](policy-claude.csv) 和 [Codex](policy-codex.csv) 分别在 4,429 和 15,018 毫秒首次命中。两组的工具说明和提示不同，不能据此估计加速比。

[虚拟设备](../virtual-board) 检查会话的画面编号，随后启动独立的 [Swift 回放](../PolicyBoard.swift)，将模型给出的参数交给产品的策略解析器与执行器。回放使用合成控件和内部新画面编号。Python 根据每次实际发出的坐标及重排规则独立核对，三项各点一次并完成状态核验才通过。首击含回放进程启动开销。模拟设备每次输入等待 30 毫秒，刷新等待 17 毫秒，**约 50 毫秒是模拟设备上的间隔**。真实 macOS 控件扫描、应用响应、遮挡和输入延迟均未计入。

## 语音首击与中途改口

单独的[语音对照记录](voice.csv)使用 Tingting185 合成语音、系统听写和真实会话。强制模型按图片选择落点，首次点中蓝块后开始改口点红块。这组走逐次点击路径，测量仍需模型决策时的等待。早期试跑与语音对照使用同轮开发构建，之后优化了控件扫描并增加完整工具列表测试。

| 会话 | 说完到点中蓝块 | 改口开始到发出取消 | 到观察到取消完成 | 改口后多点蓝块 | 改口说完到点中红块 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Claude Code | 9,777 ms | 82 ms | 1,186 ms | 0 | 10,473 ms |
| Codex | 14,392 ms | 75 ms | 1,365 ms | 0 | 15,009 ms |

取消请求发出时模型可能仍在运行。只覆盖首击后插话这一种时机。未达到说完话后 170 毫秒首次命中的目标。此前[官方演示视频分析](../latency/README.md)测的是连续任务中的视觉反应，不能拿来计算语音首击的倍数差。

## 图标定位

[120 帧逐帧数据](frames.csv)覆盖六种图标、两种分辨率。初始模板由夹具给定，每次移动都在旧位置放入干扰图标。84 次移动全部落在唯一目标内。12 次目标消失、12 次重复和 12 次近似双目标均拒绝定位。可见目标的 JPEG 解码加搜索中位数为 1.433 毫秒，P95 为 1.990 毫秒。坐标为像素。各帧独立评分，拒绝后仍继续测试下一帧。

这里只测相同尺寸下的平移。没有模型选框、模板初始化、截图、点击或应用刷新。结果无法代表真实图标缩放、旋转、窗口切换或完整视觉反应速度。

## 复测

先在评测仓库根目录构建。下列图标测试无需账号。

```sh
export OPENSKY_SOURCE=/path/to/open-skydive
./check-product --build-live > "$TMPDIR/policy-build.log"
PROBE="$(tail -1 "$TMPDIR/policy-build.log")"
python3 -B Product/track_icons.py "$PROBE" --csv "$TMPDIR/frames.csv"
python3 -B -m unittest discover -s Product
```

接下来的命令会消耗模型额度并写入专用会话历史。将 CLIENT 设为 codex 或 claude，TEST_PROJECT 设为专用空闲会话的项目目录，TEST_ID 设为该会话的 UUID。每次用单独的会话和目录。明确指定工具的条件用 `--policy` 并将评分目录改为 `$TEST_PROJECT/policy`。语音组沿用[语音回放步骤](../live-frames/README.md#复测)。

```sh
export OPENSKY_BENCH_QUICK=1 OPENSKY_BENCH_FIRST=1
python3 -B Product/model_grid.py "$PROBE" "$CLIENT" "$TEST_PROJECT" --use-account --session "$TEST_ID" --natural
python3 -B Product/latency_score.py policy "$TEST_PROJECT/natural"
```
