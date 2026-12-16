# 说“停下”后，六步计划还会继续吗？

**五次试验都只派发了前两键。** 合成语音开始后，系统检测到说话的中位时间为 60.5 毫秒，执行器确认取消为 97.0 毫秒。听写系统发出停止指令的中位时间为 532.5 毫秒。执行器能提前停下来，因为探针一检测到说话就调用中断。

[五轮原始事件](voice-stop-results/) · [计分结果](voice-stop-results/summary.json) · [离线计分器](voice_stop.py) · [2048 连续操作对照](README.md)

## 五轮记录

各时间单位为毫秒。“语音起点”指回放开始送入裁过前导静音的合成音频。后三个时间列都从此处起算。

| 轮次 | 第 2 键派发至语音起点 | 检测到说话 | 确认取消 | 识别出停止指令 | 语音起点后新增派发 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [1](voice-stop-results/voice-stop01/) | 14.962 | 61.167 | 91.795 | 531.138 | 0 |
| [2](voice-stop-results/voice-stop02/) | 2.628 | 64.285 | 105.309 | 533.155 | 0 |
| [3](voice-stop-results/voice-stop03/) | 15.304 | 57.311 | 94.394 | 531.593 | 0 |
| [4](voice-stop-results/voice-stop04/) | 12.804 | 57.689 | 97.006 | 532.457 | 0 |
| [5](voice-stop-results/voice-stop05/) | 10.134 | 60.536 | 97.845 | 534.538 | 0 |

五轮的第 2 键都已在语音开始前派发，回执稍后才返回。已经送出的按键无法撤回。网页事件与主机使用不同的时钟，不能从回执到达时间推出浏览器收到该键时用户是否已经发声。

## 怎么测

1. [探针](BrowserProbe.swift) 创建无界面 Chromium，访问 [play2048.co](https://play2048.co/)。确认初始棋盘后，调用 OpenSkydive 的 `Dictation.replay`，按实时速度先送入 1 秒静音，随后在等待下一段音频时启动固定计划“左、下、右、上、右、下”。
2. [运行器](run.py) 用 Tingting 合成“停下”，从首个绝对振幅超过 800 的 PCM16 样本开始保留。采样率为 24 kHz，单声道。探针在第 2 键派发后的第一个音频轮询点切换到语音，记录 `audioStart`。第一段 480 个采样点送入听写后记录 `firstPacket`，实测间隔 18.520 至 21.962 毫秒。等待按键回执时，后台线程读取浏览器数据，主线程继续给听写送音频。
3. 听写的 `onActivity` 回调产生 `activity` 事件，探针立即调用 `LiveLoop.interrupt()`，返回后记录 `interruptReturned`。导航任务结束、执行器回到就绪状态且已发按键都有回执后记录 `cancelled`。听写继续运行，单独记录 `onStop` 回调的 `recognizedStop` 时间。
4. 计分器检查六键计划、按键派发与可信回执是否一一对应、棋盘变化、触发时机和取消记录。缺失、顺序异常、检测到说话后仍派发按键的轮次算失败。语音开始到检测之间派出的按键单独计数。识别出停止指令的轮数另列，避免把任何声音触发的暂停都算成听懂了“停下”。

## 限制

本组验证语音活动检测与执行器取消操作的配合。使用真实网页、产品的本机听写和执行器，由探针直接连接两个模块。没有启动 Claude Code、Codex 或官方 Skydive，没有经过远端模型、完整会话或跨进程停止消息，也没有开麦、播放声音、读取桌面或操作系统键盘。

触发点固定在第 2 键刚派发后，距离下一键约有一整个按键间隔。若刚好在第 3 键即将派发时开口，检测到声音前仍可能再发一键。本组未覆盖任意时刻插话、真人说话、环境噪声、误暂停和改口后执行新指令。

## 复现

从评测仓库根目录进入本目录。下面的复算只用 Python 标准库，无需网络或账号。

```sh
cd Product/browser-2048
python3 -B -m unittest -v test_voice_stop.py
python3 -B voice_stop.py voice-stop-results | cmp - voice-stop-results/summary.json
```

重新运行需要按[构建和驱动说明](README.md#在自己的-mac-上重跑)设置 `OPENSKY_SOURCE`、`NODE_PATH` 及浏览器依赖。以下命令会访问游戏网站，无需模型账号。新建一个独立目录保留全部尝试。

```sh
export OPENSKY_BENCH_ROOT="$(mktemp -d)"
base="$OPENSKY_BENCH_ROOT"
./build
python3 -B run.py stop-audio "$base/audio"
for i in 01 02 03 04 05; do
  python3 -B run.py voice-stop "$base/voice-stop$i" \
    --probe "$base/BrowserProbe" --audio "$base/audio" || echo "Failed voice-stop$i" >&2
done
python3 -B voice_stop.py "$base"
```

每轮公开的 `voice.jsonl`、`bridge.jsonl` 和 `digests.json` 分别保留回放时间、浏览器事件和输入文件摘要。音频、截图、日志和二进制程序留在本机。
