# 连续说话、追加和改口

Agent 能否在连续听到三句话后，保留第一项意图，按最后一次改口替换第二项？两组测试均使用专用空闲会话、真实客户端与模型，以及 OpenSkydive 的会话选择、系统听写和 `VoiceAgent`。音频来自本地合成，模型接收听写文字。全程不打开麦克风、不读屏、不显示测试板、不发送鼠标或键盘事件。

[查看固定间隔与工具等待的实测、失败样本及逐次数据](stream-results/README.md)。

## 实验一 · 在工具运行期间插话

1. 在快速模式恢复聊天。播放「勾选每日新闻」。第一条听写前附加测试说明，要求只调用一次 `opensky_status`，等待补充语音，只回复最终选中的项目名称。
2. 观察到工具真正开始等待后，向同一个听写器按实际时长送入「再加上天气预报」，接着送入 500 毫秒静音和「不对，把天气预报换成电影推荐」。两句之间不等模型回复或客户端回执。只发送稳定的听写结果，语音活动和中间识别结果也交给产品处理。
3. MCP 测试工具只允许一次无参数的状态查询，等待 11 秒后返回 `Wait completed.`，不提供项目名称或正确答案。两条更新都必须在实际等待期间写出。最后只接受「每日新闻」和「电影推荐」，允许顺序与常见标点差异。再观察一秒，核对答案、进程、选中会话和中断次数。

## 实验二 · 固定间隔连续说话

`--natural` 模式在三句话之间各送入一次相同的静音片段。前一轮是否结束、模型是否回答、客户端是否已回执，都不改变播放时间。第一句只加「按每次语音更新模拟清单，始终仅回答当前所有选中项目，不要调用工具或实际操作电脑。初始要求是」的说明。所有工具调用都会被拒绝并使该次测试失败。

同一连接可能出现三种情况。模型一直没完成时，后两句都追加到第一轮。模型完成一次时，会开始第二轮。每一句提交前上一轮都已经完成时，则是三轮。测试保留每次提交的类型和时间，不强求同一轮。三种情况使用相同的最终答案要求。

## 复测

使用 macOS 26 及以上、中文系统听写、Tingting 语音和与产品源码匹配的 Swift 工具链。设置 `OPENSKY_SOURCE` 指向支持语音更新的 OpenSkydive 仓库，`OPENSKY_BENCH_ROOT` 和 `TMPDIR` 指向独立测试目录。以下命令从评测仓库根目录执行，不启动客户端。

```sh
./check-product --build-warm > "$OPENSKY_BENCH_ROOT/stream-build.log"
PROBE="$(tail -1 "$OPENSKY_BENCH_ROOT/stream-build.log")"
SAMPLES="$OPENSKY_BENCH_ROOT/stream-samples"
python3 -B Product/stream_turns.py audio "$SAMPLES" --gap-ms 500
python3 -B -m unittest discover -s Product
```

可另用 `"$PROBE" --stream-audio "$SAMPLES"` 检查系统听写。此模式在第一句后也不等工具，紧邻的语音可能被合并。这个结果只用于诊断分句。

以下两条命令使用已登录的账号，在指定聊天里留下测试历史并消耗额度。分别准备独立空闲的评测项目和会话，变量为各自的项目路径和会话 UUID。复用同一份 WAV 文件与构建，测试目录已存在时会拒绝覆盖。

```sh
python3 -B Product/stream_turns.py run "$PROBE" codex "$CODEX_PROJECT" \
  --session "$CODEX_SESSION" --samples "$SAMPLES" --use-account
python3 -B Product/stream_turns.py run "$PROBE" claude "$CLAUDE_PROJECT" \
  --session "$CLAUDE_SESSION" --samples "$SAMPLES" --use-account
```

实验二另外准备两个新项目及对应用于评测的空闲会话，以下命令示范 800 毫秒间隔。`--natural-audio` 只测连续听写，不消耗账号额度。后两条命令会使用已登录的账号。

```sh
NATURAL="$OPENSKY_BENCH_ROOT/natural-samples"
python3 -B Product/stream_turns.py audio "$NATURAL" --gap-ms 800
"$PROBE" --natural-audio "$NATURAL"
python3 -B Product/stream_turns.py run "$PROBE" codex "$SECOND_CODEX_PROJECT" \
  --session "$SECOND_CODEX_SESSION" --samples "$NATURAL" --natural --use-account
python3 -B Product/stream_turns.py run "$PROBE" claude "$SECOND_CLAUDE_PROJECT" \
  --session "$SECOND_CLAUDE_SESSION" --samples "$NATURAL" --natural --use-account
```

原始打点在项目的 `stream/events`、`stream/actions`（无工具调用时没有此文件），诊断信息在 `stream/errors`。只重算用 `python3 -B Product/stream_turns.py score "$CLIENT" "$PROJECT/stream"`。原始日志留在本机，分享结果前去除本机环境、路径和会话信息。

## 读数与限制

- 实验二的 `speech` 数组保留去除标点后的听写结果。以第一句音频开始为零点，`stable_ms`、`sent_ms`、`ack_ms` 分别记录听写稳定、管道写完和 Codex 回执的相对时刻。根据产品 `submitted` 计数区分新一轮 `start` 和本轮追加 `update`。Codex 额外校验每次实际写入的命令与回执。Claude Code 的回报在 `claude_receipts` 中单列。
- 实验二的 `complete` 事件取自产品接收客户端消息后，`VoiceAgent.completed` 计数增加时的 `VoiceAgent.answer`。输出中的 `completions[].answer` 表示**当时产品保存的回答**。若用户已开口，产品可能抑制上一轮答案，此时空字符串会记作 `other`。查看独立的 `model` 事件才能了解客户端当时返回了哪类文字。`host` 仅记录产品回答类别变化，测试不渲染界面。完成时间取自 `complete`，即使回答在尾部静音播完前到达，也不会把剩余静音算入耗时。
- 实验一中 Codex 只允许一次 `turn/start` 和两次指向同一个回合的 `turn/steer`，`steering_acks` 记录经核对的回执数量。Claude Code 使用同一进程的三条 `user` 消息。`claude_receipts` 分开记录回显与结果中的累计提交数、回报编号数和匹配数。未提供编号时后两项为零，写入成功本身无法证明服务端已理解。
- `final_correct` 核对客户端最后答案和产品最终答案。严格评分只接受两个正确名称，忽略顺序、空格和指定的常见标点。带引导语或额外说明的回答会被归到其他类别，人工解读应另列。`old_model_after_revision` 与 `old_host_after_revision` 分别检测改口听写稳定之后，模型完整消息和产品回答中是否仍出现「天气预报」或只有「每日新闻」。后者为真会判失败。这项检查按文字匹配，也会标记解释中提及被替换项目的情况。
- `addition_` 和 `revision_` 分别对应追加和改口。`audio_end_to_write_ms` 从本段 WAV 送完算到客户端管道写完，合成语音保留自然尾静音，允许负值。`transcript_to_write_ms` 从听写稳定算到管道写完。
- `quiet_tail_ms` 逐段报告 24 kHz PCM16 最后一个绝对值大于 100 的样本后的时长。固定间隔模式把它加回文件结束后的耗时，得到 `estimated_voice_end_to_write_ms` 和 `estimated_voice_end_to_answer_ms`。阈值只用于估算合成语音的结束点。`late_finals` 统计新一段声音已经开始才送达的旧听写定稿。
- `final_write_to_answer_ms` 从改口写完算到产品完成回答，实验一还包含工具剩余等待时间。实验二的 `final_audio_end_to_answer_ms` 则从最后一段语音文件送完算到产品完成回答。`tool_end_to_answer_ms` 从工具结束等待算到产品完成回答。计时均采用本机单调时钟。
- 判分使用未取整的时钟值。固定间隔实验中，每轮完成必须晚于或等于本轮最后一次写入及对应的 Codex 回执，且不能晚于下一轮开始。每轮都要有该轮的模型输出。改口对应的最终输出必须在最后一次提交或 Codex 回执之后、产品记录完成之前到达。工具等待实验同样拒绝先记下回答、后收到模型结果的轨迹。两组都要在回答后再观察至少一秒。时序不成立时，命令报告 `incomplete`，不输出成功延迟。
- 会话重启、听写错误或合并、违规调用工具、超时等均无法通过。实验一还会拒绝替换回合和错过等待窗口的结果。报告实测时保留失败轮次。固定等待用于检测中途更新，不能拿它推算真实点击延迟、停止距离、服务端首个 token 或真人说话后系统的反应时间。

[连续四轮的语音到模拟点击基线](warm-turns.md) 可另行测量完整操作路径。
