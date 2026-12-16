# 同一会话连续四句语音

这个测试观察首次连接完成后，连续几句独立指令分别要等多久。启动一次真实客户端，恢复一个专用聊天，保持同一进程、会话和系统听写器。默认等上一句完成才开始下一句，期间持续送入静音。固定节奏模式只等待首轮准备。两种模式均不覆盖长时间闲置后恢复。

使用 Tingting 185 语速合成四句「勾选每日新闻」「勾选天气预报」「勾选体育新闻」「勾选电影推荐」。六个复选框初始都未选，财经新闻禁用，科技新闻可选但无关。模拟窗口保持行位置，每次操作更新选中状态。每句仅允许一次正确点击。最后关闭附图，在同一连接上依次要求只回复 31、42、57，作为不调用工具的文字对照。

- 基线每句都给模型发送本轮听写结果、合成首图和完整控件列表，使用产品工具说明。即使模型返回 `continue_ids`，下一句仍发送给模型。
- 加 `--continuation` 后，每次模型调用成功后，只有当轮模型主动提供的 `continue_ids` 能建立新绑定。题目后续目标不会提前发给模型。创建映射后有效时间由产品 `VoiceBindings` 决定，当前为 45 秒。在新控件快照上匹配到的指令直接调用产品执行器，结果记为 `local`。未提供有效绑定、超时或没匹配时，清除旧绑定，交回同一模型处理，记为 `model`。已匹配的控件发生身份冲突等错误时终止。
- 加 `--frame-ms 60` 后，四句均等待虚拟首帧，走产品的 `VoiceDesktopTurn.open`。参数可选 0、60、250 毫秒。用 `opening`、`frame` 和 `granted` 事件检查等待顺序。只有本机路径通过同一个 `VoiceDesktopTurn.perform` 执行。模型路径在核验后关闭虚拟授权，按原有附图及虚拟 MCP 路径另行执行。系统授权、真实窗口扫描和跨进程传输未在虚拟首帧里模拟。
- 加 `--continuation --frame-ms 60 --paced --between-ms 800` 后，第一轮模型必须提名后续控件。第二、三句音频结束后立即送下一段前置静音，不等听写定稿或点击完成。若语音粘连、下一次发声中断未完成的操作、控件缺失或发生模型回退，整组失败。不要从失败组抽取成功的句子计算平均速度。详见[固定节奏实测](voice-p0/README.md)。
- 加 `--background` 后，合成画面说明和测试工具要求模型提交 `background: true`，并用对应的 `job_id` 查询结果。此选项刻意要求覆盖待处理分支。可以与 `--continuation` 合用，后者命中时不经过模型。默认模式保留原有同步判分，不能在后台模式中静默改走同步。测试用虚拟 MCP 路由，Swift 子进程负责运行真实的 `AgentAccess.enqueueChecked` 和 `DesktopJobs.wait`。没有触发 Mac 系统输入、真实焦点切换或浮窗的跨进程核验。
- 虚拟板只接受当轮一次性画面编号。编号自附图起 30 秒失效，模拟操作子进程最多等 10 秒。连接等待上限 40 秒，单句自声音播完起或文字发出起最多等 55 秒，整个运行最多等 500 秒。超时、拒绝、断线、重连、插话、漏点、错点、重复操作或文字回答错误均不能计为通过。

[查看实测、失败样本和改口结果](warm-results/README.md)。若要复测带停顿的对照，在下面两条 run 命令都加上 `--between-ms 800`。默认值为 0。该参数仅在第 2–4 句之前加入静音，保留每段讲话的全部样本和结束点。每条指令仍须是最终的“勾选”加对应名称。非看屏语句不能获得测试图，整组不能记为通过。

## 复测

macOS 26 以上，安装中文系统听写及 Tingting 语音。使用与产品源码匹配的 Swift 工具链。设置 `OPENSKY_SOURCE` 指向产品仓库，`OPENSKY_BENCH_ROOT` 和 `TMPDIR` 指向独立测试目录。在评测仓库根目录执行。以下步骤不启动客户端。

```sh
./check-product --build-warm > "$OPENSKY_BENCH_ROOT/warm-build.log"
PROBE="$(tail -1 "$OPENSKY_BENCH_ROOT/warm-build.log")"
SAMPLES="$OPENSKY_BENCH_ROOT/warm-samples"
python3 -B Product/warm_turns.py audio "$SAMPLES"
python3 -B -m unittest discover -s Product
```

构建只在复制出的 BenchProbe 中插入进程、管道写入完成、首段文字回复的计时钩子。源码位置变化导致钩子无法唯一定位时，构建会失败。音频为 24 kHz 单声道有符号 16 位 PCM，0.wav 为一秒静音，1–4.wav 在合成后裁掉末尾绝对振幅不超过 800 的样本。

下列命令会启动已登录的真实客户端、消耗模型额度、在指定会话留下测试历史。每次使用独立、空闲、专用于评测的聊天。将 CLIENT 设为 codex 或 claude，PROJECT 和 SESSION 分别为其项目目录和会话 UUID，另一组使用 SECOND_PROJECT 和 SECOND_SESSION。两组复用同一构建和同一批音频。运行目录已存在时拒绝覆盖。

```sh
python3 -B Product/warm_turns.py run "$PROBE" "$CLIENT" "$PROJECT" \
  --session "$SESSION" --samples "$SAMPLES" --use-account > "$PROJECT/baseline.csv"
python3 -B Product/warm_turns.py run "$PROBE" "$CLIENT" "$SECOND_PROJECT" \
  --session "$SECOND_SESSION" --samples "$SAMPLES" --use-account --continuation > "$SECOND_PROJECT/continuation.csv"
```

实测可在基线命令增加 `--frame-ms 60 --between-ms 800`，在复用命令增加 `--frame-ms 60 --between-ms 800 --paced`。仅比较路由时两边都去掉 `--paced`，让节奏保持一致。每次都用新的专用聊天。

不加 `--samples` 会在新目录中重新合成。运行时读取合成音频和模拟画面，不开麦、不采集桌面、不发送系统鼠标或键盘事件。原始打点保存在各项目下的 `warm/events` 与 `warm/actions`，另有 `errors` 记录错误。失败保留现场。只重算已有结果可用 `python3 -B Product/warm_turns.py score "$CLIENT" "$PROJECT/warm"`，不会启动客户端。

## 怎样读计时

如果设置了首帧延迟，会增加四列。`candidate_from_audio_end_ms` 表示首次匹配候选时距话尾的时间，负数表示在话尾前。该事件可能来自定稿回调，不代表已理解或已操作。`open_to_frame_ms` 是请求到首帧，`frame_to_grant_ms` 是首帧到模拟授权。`prescan` 为 1 表示定稿后调度过预查，不证明真实 Mac 已并行完成窗口扫描。

所有时间均以本机单调时钟记录，输出单位为毫秒。命中指模拟设备发出点击的时刻，Python 按实际坐标独立校验目标。连接时间另取 `ready - connect`，不计入第一句。

评分器分开核对客户端和虚拟工具日志，检查 30 毫秒的模拟设备等待和 17 毫秒的刷新等待。45 秒的复用期限从最近一次模型调用 `opensky_act` 算到本机选定操作，模型收尾也会消耗这段时间。本机命中不会续期。日志只能独立核对期限，具体绑定是否有效由运行时的 `VoiceBindings` 检查。

| CSV 列 | 起止点 |
| --- | --- |
| audio_end_to_transcript_ms | 最后一段音频送完至听写结果稳定 |
| ready_input_to_pipe_ms | 听写稳定或发出文字指令至写完客户端输入管道 |
| pipe_to_tool_ms | 写完管道至虚拟设备收到操作请求，含客户端、网络、服务端和工具传输等待 |
| tool_or_local_transcript_to_hit_ms | 模型路径从工具请求算到命中，本地路径从听写稳定算到命中 |
| audio_end_to_hit_ms | 说完至命中，包括听写 |
| input_end_to_completion_ms | 说完或文字指令发出至本轮完成，包括点击后等待 |
| pipe_to_text_delta_ms | 纯文字轮次从写完管道到收到第一段非空回复，客户端未提供增量时留空 |

模型路径每次用独立回放进程执行操作，本地路径在测试驱动进程内执行。两者都模拟 30 毫秒输入等待和 17 毫秒刷新。模型会话真实，控件状态、工具桥、绑定交接和点击为评测夹具。数字无法代表真实窗口扫描、真实点击或服务端首 token，不能据此单独判定模型唤醒耗时。复测时应同时列出四轮的实际路径、命中时间和失败次数。


## 可选的 Codex 实时连接探针

在安装了 Codex CLI、Python 3.12 和 aiortc 的隔离环境中可运行 `python3 -B Product/codex_realtime_probe.py --use-account`。默认不启动客户端。启用后需要已登录的账号、网络和相应服务额度。探针新建一次临时线程，限定 OpenAI 提供方，显式指定线程模型，关闭启动上下文和工具。它只交换 WebRTC 连接信息，不发送用户消息、音频或画面。它不会打开现有聊天。

只有服务端在 `session.started` 返回一致的模型名时才报告 `matched`。模型未知、名称不同、超时和失败均以非零状态退出。这次 Codex 0.169.0 实测建立了连接，收到事件后输出 `status=unknown model=unknown`。即便名称一致，仍需另外验证真实会话上下文、媒体输入和桌面工具。产品未启用该通路。


## 后台回执

在上述真实会话 `run` 命令追加 `--background --continuation --between-ms 800`。每次运行都要使用新的测试目录。检查动作提交到接收、接收到模型查询、接收到设备核验完成、设备完成到工具返回核验结果、工具返回到客户端本轮结束五段时间。接收至首次查询与接收至设备完成可能重叠，不能将两者相加。工具进程启动开销计入提交到接收时间。只有一次正确输入、同一回执、系统状态核验、工具查询和客户端收尾全部成功才得分。见[实测](verified-plan/sessions/README.md)。
