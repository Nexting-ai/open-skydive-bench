# 后台实测语音改口

测试同一句「连续点击蓝色方块」首次命中后，立即改说「点击红色方块」。每次命中蓝块都改变它的位置。两种模式分别重连同一条**专用测试聊天**。只使用合成输入和内存设备，不需要桌面授权，不使用麦克风、屏幕内容或系统点击。

- `model` 调用产品的 VoiceAgent、真实客户端和虚拟 MCP。使用 quick 模式、首帧附图和 [LiveAgent](../LiveAgent.swift) 的测试板说明，强制两次指令都经模型看图选择坐标。模拟焦点等待 30 毫秒。虚拟设备不会因取消而自动过滤迟到的蓝块点击。这组明确中断旧模型请求，未覆盖连续 final 模式下的轮内追加。
- `local` 建立真实连接后，不给模型发任务。[SessionReplay](../SessionReplay.swift) 直接用产品 SessionAction、SessionExecutor 和 LiveLoop 做本机执行对照。语音活动回调调用取消和 stop()，计时到 stop() 返回和旧任务实际结束。Claude Code 的初始化握手不会给出已恢复聊天身份，需等模型那组首条消息才验证。请勿将本机组解释为模型反应速度。

两组都用产品的 Dictation.replay 与系统本机听写。驱动一次送 20 毫秒音频，时钟为 Mac uptime。第二句开始时，验证旧任务仍在运行。旧动作次数从音频中第一个绝对振幅大于 800 的样本开始计。若没有多余点击，最后一次旧命中的延迟为空。蓝块首次命中触发后才开始改口，无法穷举刚好又在点击的时刻。零误点仅适用于本次回放。

## 2026 年 12 月 15 日 22:55 的构建

这次保留 160 毫秒安静前缀，混合声音仍保留 240 毫秒。两条新的专用聊天各自回复 READY 后退出。复测时先恢复会话做本机对照，再次恢复后做模型看图。两个客户端并行，各模式各跑一次，沿用前一批逐字节相同的录音。表内单位为毫秒，空白表示该路径没有相应事件。

| 客户端与操作方式 | 起声到语音活动 | 起声到本机旧任务退出 | 起声到写完取消 | 起声到客户端中断事件 | 改口后多点蓝块次数 | 改口话尾到命中红块 |
|---|---:|---:|---:|---:|---:|---:|
| Claude Code，模型看图 | 53.73 |  | 67.97 | 77.48 | 0 | 4027.34 |
| Codex，模型看图 | 53.80 |  | 68.21 | 75.07 | 0 | 20892.56 |
| Claude Code，保持连接本机执行 | 53.74 | 53.92 |  |  | 0 | 551.80 |
| Codex，保持连接本机执行 | 53.67 | 53.86 |  |  | 0 | 545.52 |

[复测数据](final-results/summary.json) · [可复算事件](final-results/events.json) · [构建说明](final-results/manifest.json) · [源码摘要](final-results/sources.sha256)

四组在旧任务仍活跃时改口，都按要求停止并命中红块。两个客户端的中断回执含义不同。模型组的总耗时还受推理、网络及工具调度影响，不能将两版差值归因于静音前缀变化。

## 2026 年 12 月 15 日 22:44 的构建

使用新建并完成过一轮 READY 问答的两个独立测试会话。两条客户端流程并行，每个客户端先跑本机组，再重连同一测试会话跑模型组。每组只有一次尝试，四组都在改口时仍有未完成的旧任务。下表时间单位为毫秒，空白表示该路径没有相应事件。

| 客户端与操作方式 | 起声到语音活动 | 起声到本机旧任务退出 | 起声到写完取消 | 起声到客户端中断事件 | 改口后多点蓝块次数 | 改口话尾到命中红块 |
|---|---:|---:|---:|---:|---:|---:|
| Claude Code，模型看图 | 53.23 | | 72.99 | 100.12 | 0 | 3967.73 |
| Codex，模型看图 | 55.03 | | 73.56 | 78.14 | 0 | 9304.69 |
| Claude Code，保持连接本机执行 | 53.90 | 54.12 | | | 0 | 620.81 |
| Codex，保持连接本机执行 | 54.72 | 55.02 | | | 0 | 624.36 |

[实测数据](results/summary.json) · [可复算事件](results/events.json) · [构建说明](results/manifest.json) · [源码摘要](results/sources.sha256)

这批数据来自美东时间 22:44:12 的工作树快照。基线提交之后的功能改动已在构建里，后续对真实系统选项卡分组的调整没有进入该快照。色块组不使用真实的窗口控件。旧版以轮询结果计时，在同一组模型试验中要到 886 和 711 毫秒才观察到中断结束。直接记录客户端中断回调后，确认两条工具路径的中断事件均比轮询更早，不能把计时方式变化解读成产品性能提升。

## 复算

在 Benchmark 根目录运行。只用 Python 标准库，无需账号。

```sh
python3 -B -m unittest discover -s Product/interruption-p0
python3 -B Product/interruption-p0/interruption.py Product/interruption-p0/final-results/events.json
python3 -B Product/interruption-p0/interruption.py Product/interruption-p0/results/events.json
```

脚本先复用 [历史判分](../live_score.py)，再检查精确样本边界、任务状态、听写是否对应指令、取消管道写入、事件归属和时序。只有虚拟设备实际命中正确新目标且旧任务停止证据齐全才通过。缺记录不按 0 毫秒处理。事件时间为相对本次 connect 的秒数。

| 输出字段 | 含义 |
|---|---|
| onset_to_activity_ms | 估计改口起声到语音活动回调 |
| onset_to_stop_return_ms | 本机停止函数返回 |
| onset_to_local_task_end_ms | 本机上一条执行任务退出 |
| onset_to_revoke_request_ms | 产品请求撤销旧通道之后的时间戳。虚拟板没有真实桌面授权，不能用这个时间表示桌面执行已经停下 |
| onset_to_cancel_write_ms | 完整取消请求写入客户端 stdin |
| onset_to_client_event_ms | Codex 收到对应轮次状态为 interrupted 的 turn/completed，Claude Code 收到对应 interrupt 的成功 control_response。两者都不证明服务端何时停止推理 |
| old_hits_after_onset、onset_to_last_old_hit_ms | 实际多点蓝块的次数及最后一次相对改口起声的时间 |
| red_end_to_hit_ms | 改口末尾最后一个有效样本后到首次正确命中红块 |

其余同名字段沿用 20 毫秒分块的旧口径。cancel_request_ms 和 cancel_observed_ms 是驱动轮询到状态变化的时间上界，特别是在播放第二段音频时轮询间隔可能比较长。首块可能在其 20 毫秒时长起始处整体交给识别器，短延迟的解释要保留这部分误差。

## 独立复测

macOS 26 以上，已安装本机中文听写和参考声音。先把 `RUN` 设为本机新的临时目录，`OPENSKY_SOURCE` 设为产品源码根目录。构建只在独立副本加入时间戳，限制入口只支持虚拟设备模式与合成图片标尺，不修改产品。检查构建输出和客户端配置后再用真实账号。

```sh
mkdir -m 700 "$RUN"
export TMPDIR="$RUN"
PROBE="$(python3 -B Product/interruption-p0/build.py "$OPENSKY_SOURCE" "$RUN")"
python3 -B Nexting-Voice/generate.py --reference "$RUN/samples"
mkdir -m 700 "$RUN/runs" "$RUN/runs/claude" "$RUN/runs/codex"
```

在两个专用目录各新建一个对应客户端的独立测试会话，只要求回复 READY。退出后填写相应的测试 UUID。以下命令将消耗账号额度，向模型发送文字与合成图像，并写入测试会话。不要使用个人聊天。程序会检查项目路径和会话身份。原始日志可能记录路径或错误信息，请只公开复核过的脱敏结果。

```sh
export OPENSKY_BENCH_QUICK=1 OPENSKY_BENCH_FIRST=1
for client in claude codex; do
    if [ "$client" = claude ]; then session="$CLAUDE_TEST_ID"; else session="$CODEX_TEST_ID"; fi
    python3 -B Product/live_cases.py "$PROBE" "$client" "$RUN/runs/$client" "$RUN/samples" \
        --session "$session" --cases Tingting185 --use-account --connected-local
    python3 -B Product/live_cases.py "$PROBE" "$client" "$RUN/runs/$client" "$RUN/samples" \
        --session "$session" --cases Tingting185 --use-account
done
python3 -B Product/interruption-p0/interruption.py "$RUN/runs" --extract "$RUN/events.json" > "$RUN/summary.json"
```
