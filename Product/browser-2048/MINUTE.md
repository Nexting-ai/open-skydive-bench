# 2048 连续一分钟，第七键还要等多久？

**会卡。** 两个真实客户端各完成三局。网页收到了 572 次方向键，组内 476 个间隔全部在 170 ms 以内。跨组 90 次，最快 1.59 秒，中位 3.04 秒，最慢 9.95 秒。即使在第一键后就准备把图发回去，下一组六键也没有一次及时接上。

这里有两层限制。[OpenSkydive 0.8.7 build 22](https://github.com/Nexting-ai/open-skydive/tree/ea62bd48c41739b0e80d9c68d751feb9d68d1a80) 的同一次自动操作最多六个输入。每局首次满六键后，我们用新帧在原额度内尝试第七键，设了一个不会派发真实按键的检查函数。六局都在进入它之前被拒绝，记录为 `budgetBlocked`。[产品回归测试](https://github.com/Nexting-ai/open-skydive/blob/ea62bd48c41739b0e80d9c68d751feb9d68d1a80/Tests/AssistantCoreTests/NavigationPlanTests.swift#L54-L83) 也覆盖了这一点。**等几秒或再看一张图都不会恢复次数。**

为了单独测后面的决策速度，只有[后台探针](Minute.swift)在每组后给隔离网页建立新的六键额度。整局沿用同一棋盘、同一临时 Agent 会话、同一条语音请求。没有修改桌面程序的授权或输入上限。

![六局网页按键时间轴，短竖线是实际按键，组与组之间的空白是等待](minute-timeline.svg)

每行从网页收到第一键开始。蓝色等六键结束再给图，绿色提前给图。第六到第七键、第十二到第十三键的间隔都计入换组。时间轴右端的空白单独记录，未凭空补一组。

[完整结果](minute-summary.json) · [逐局原始记录](minute-results/) · [计分器](score_minute.py) · [六步短测](README.md)

## 六个完整的一分钟

| 客户端 | 交图方式 | 说完到首键派发 | 第 6 → 7 键 | 换组中位 | 换组最长 | 换组次数 | 按键 / 推算有效移动 | 得分 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Code | [等六键结束](minute-results/claude-minute03/) | 8.36 s | 3.19 s | 3.19 s | 4.87 s | 15 | 95 / 74 | 572 |
| Codex | [等六键结束](minute-results/codex-minute02/) | 9.49 s | 3.15 s | 3.61 s | 4.06 s | 14 | 90 / 未知 | 936 |
| Claude Code | [提前给图 1](minute-results/claude-overlap01/) | 10.00 s | 1.88 s | 2.24 s | 9.95 s | 18 | 114 / 76 | 580 |
| Codex | [提前给图 1](minute-results/codex-overlap01/) | 22.60 s | 3.12 s | 2.72 s | 4.65 s | 17 | 105 / 未知 | 1024 |
| Claude Code | [提前给图 2](minute-results/claude-overlap02/) | 10.65 s | 1.84 s | 2.61 s | 3.70 s | 18 | 114 / 88 | 760 |
| Codex | [提前给图 2](minute-results/codex-overlap02/) | 18.71 s | 6.86 s | 6.49 s | 8.43 s | 8 | 54 / 52 | 452 |

每次按键都收到网页的可信事件。2048 中有的方向不会移动任何数字。只在相邻稳定画面都能读取时，根据棋盘和分数变化[推算有效步数](README.md#怎么判断真的走了几步)。部分方块颜色超出已验证的范围时保留原始色值和可见分数，整局移动数标为未知。网站随机出块，每个条件样本有限，测试期间不同客户端可能同时运行。这里按实际间隔汇总，不能据此给模型排名或估算提前给图的固定收益。

### 时间去哪了

- **等六键结束**。收到最后一键的回执后，获取稳定画面中位需要 268 ms 和 317 ms。准备把图发回客户端到收到下一次操作请求，中位又用了 2.77 秒和 3.23 秒，依次为 Claude Code 和 Codex。
- **提前给图**。第一键后返回一张预览和正在排队的五个方向，执行器继续操作。预览可能仍有动画，也无法预知后来随机出现的方块。每键取回画面，组末仍检查稳定棋盘。下一组按键由 Agent 决定，未用固定循环补空档。换组前能重叠的时间中位仅 471 ms，准备回图到收到下一次请求的中位时间为 3.09 秒。这里包含工具传输、客户端处理和模型决策，无法单独剥离模型耗时。
- 第一轮提前给图时，取到图后可能还在等调度。61 个跨组样本中有 7 次没赶在第二键前准备好回包，其中 4 次连第六键都已派发。第二轮要求开始回包后才派发第二键，26 次全部满足。只看两轮中按时回包的 54 次，换组中位仍为 2.66 秒，最短 1.59 秒。日志里的 `returnFrame` 在编码和写出前记录，实际模型收到图的时间更晚。
- 从第一键派发开始，探针在每次派发前检查 60 秒时限，允许最后一组截短。已经派发的按键可以稍后收到回执。浏览器间隔只用页面自身的 `performance.now()` 相减。主机记录的 `keydown` 是收到驱动回执的时刻。时限事件有时会等工具调用返回才记入，不能用它替代派发时限。每次换组的明细都在 `boundaries` 中。

## 插话能否拦住旧动作

另外跑了四个短会话，沿用同一条听写流，实时回放合成的“停下”。计时从开始回放裁掉前导静音的音频算起，包含第一包音频的等待。用本机检测到发声的回调写入本次试验的停止标记，隔离执行器在派发前检查。**这条实验通道没有覆盖真人麦克风、桌面授权、噪声误触或改口后新指令能否接着执行。**

| 插话时机 | 客户端 | 检测到发声 | 识别出“停下” | 后续按键 |
| --- | --- | ---: | ---: | --- |
| 第八键开始派发后 | [Claude Code](minute-results/claude-barge01/) | 140 ms | 531 ms | 多发第九键，167 ms 确认取消 |
| 第八键开始派发后 | [Codex](minute-results/codex-barge01/) | 139 ms | 526 ms | 多发第九键，152 ms 确认取消 |
| 第六键结束，等下一组 | [Claude Code](minute-results/claude-barge-wait01/) | 139 ms | 525 ms | 1.37 秒后下一组到达，拦截，未发第七键 |
| 第六键结束，等下一组 | [Codex](minute-results/codex-barge-wait01/) | 137 ms | 532 ms | 1.49 秒后下一组到达，拦截，未发第七键 |

组内插话以第八键的主机派发为触发点。两次从开口到检测到发声的时间都超过一个按键间隔。检测后没再发新键，确认取消后继续观察至少一秒。换组插话在第六键回执后约 340 ms 开始，识别出停止后继续观察至少十秒。两个迟到请求都在执行前被取消，浏览器已关闭，后续的停止调用也被测试桥拒绝。最终两个客户端都在线且没有进行中的任务。

因此，下一步值得测的是让 Agent 先给出“看到什么情况就做什么”的短策略，每一步由本机核对最新画面并决定能否继续，Agent 在后台调整策略。用户开口、接管或目标改变时，立即作废旧策略和迟到的请求。无法验证时暂停。这次仅验证了逐组六键和预览并行的局限，尚未验证这种策略能否连续运行。

## 复测和失败记录

音频由 macOS Tingting 合成“玩一下二零四八，连续玩一分钟，尽量合并数字。”并按原速分包交给 OpenSkydive 的本机中文听写。客户端收到听写文本和六键操作要求，通过工具获取 [play2048.co](https://play2048.co/) 的游戏画面。使用独立无界面 Chromium，未接触桌面、真人麦克风或已有聊天。未测试官方 Skydive。170 ms 仅作为相邻按键的对照值。

保留了 5 次首键前的失败。两个 `setup00` 没有进入工具调用，随后把提示合并为一行。两个 `minute01` 载入了网站，首帧校验失败。之后修复了读图时离屏画布反复叠加半透明像素的问题。`claude-minute02` 未记录到网页就绪，无法从日志确定原因。它们不计入间隔分布，后续补测单列。开发中分阶段更新过驱动和探针，`digests.json` 记录每次实际文件的 SHA-256。

在 `Product/browser-2048` 离线复算，无需账号。

```sh
python3 -B -m unittest -q test_minute
python3 -B score_minute.py minute-results | cmp - minute-summary.json
python3 -B minute_timeline.py | cmp - minute-timeline.svg
```

重新实测前按[构建和驱动说明](README.md#在自己的-mac-上重跑)配置并构建探针。以下命令使用已登录的客户端，**会发送识别文本和游戏截图并消耗账号额度**。每个目录只用一次。重试时递增编号，保留失败记录。当前版本运行提前交图时都采用第二轮的调度方式。

```sh
base="$OPENSKY_BENCH_ROOT"
python3 -B run.py minute-audio "$base/long-audio"
python3 -B run.py stop-audio "$base/brake-audio"
cp "$base/brake-audio/onset.wav" "$base/brake-audio/stop.wav" "$base/long-audio/"
mkdir "$base/minute-results"
for client in claude codex; do
  for mode in minute overlap barge barge-wait; do
    python3 -B run.py "$mode" "$base/minute-results/$client-${mode}01" \
      --probe "$base/BrowserProbe" --audio "$base/long-audio" \
      --client "$client" --use-account || echo "Failed $client-$mode" >&2
  done
done
python3 -B score_minute.py "$base/minute-results" > "$base/minute-summary.json"
```

公开记录仅保留事件和摘要。临时目录还含本地日志、二进制、音频和运行配置，请勿整体发布。
