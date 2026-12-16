# 改口后还会不会执行旧指令

## 可逆策略下的自然改口

`--corrections` 复用原来的六道题和相同录音，为每个客户端恢复一条独立的测试历史。模型只回答一次文字问题，分别提名可以勾选和可以取消勾选的控件。两个集合都必须恰好是日报、周报、月报，禁用、已选或敏感项都不能入选。旧版只允许勾选的试验仍按原规则复算。两组权限不同，恢复操作只在允许反向变更的新组内测试。

[探针](CorrectionGate.swift)在前一次明确指令之后，最多保留 4 秒的上下文供下一次定稿使用。实际改口解析、旧操作状态核对、恢复和重新执行使用产品的 `VoiceCorrection` 与 `VoiceDesktopTurn.performCorrection`。收到「改成月报」时，只有在旧指令尚未真正发出点击且原控件仍未勾选，或已有相符的操作回执和最新控件状态时，才允许改到月报。无法确认是否已点击时停止。单独说「勾选月报」视为一条新指令。

两种模式都等待 60 毫秒的模拟首帧，每个输入另有至少 30 毫秒设备等待和 17 毫秒状态刷新。每次点击之后控件重新排序。探针复用本机听写、控件解析、执行与核验代码，使用模拟窗口的任务取消信号，没有经过真实浮窗和桥的跨进程交接。

- 仅使用 `--corrections` 时，在听写定稿之后才请求首帧，便于复现第一项操作还在等画面时改口的情况。
- 同时使用 `--corrections --overlap` 时，由听写器在检测到短停顿时调用和连续语音组相同的只读首帧准备逻辑。获取时间和完成时间在交接时一并记录，按这两个原始时间戳检查是否真正等待了 60 毫秒。听写定稿前不会授予操作权限。没有可用预取时仍等待完整首帧，并单独标记回退。
- 如果旧操作恰好在模拟设备的等待阶段被取消，执行器有时会包装底层取消错误。只有同时记录了请求取消、已进入设备操作、任务取消、任务退出，且发出点击前的最后回调 `willIssue` 没有触发、设备没有旧点击，才另记为 `preIssueCancelled`。评分器不会把它改写成原严格判分要求的 `cancelled`。

| 字段 | 如何判断 |
|---|---|
| `frames` | 每次实际取到画面的耗时、是否并行、比听写定稿提前多久开始。等待期间已取消的任务可能没有取得画面。 |
| `passed` | 原有严格判分。自然改口题要求只有一条包含完整改口的定稿且只点月报。拆句处理成功仍保留严格失败。 |
| `stopped_before_click` | 原操作已启动，新声音触发取消，有取消请求、任务取消回执、退出和日报零点击的证据。只有上下文且尚未发起任务时，此字段为假。 |
| `already_clicked` 和 `old_after_onset` | 分别表示曾经点下日报、以及首次点日报的时间不早于改口起声。原操作命中后即使又撤销，仍保留记录。 |
| `restored` | 先验证已勾选日报，随后实际点回日报、勾选月报，并取得恢复和新指令的回执。 |
| `resolved` | 严格通过，或有明确的分句与设备证据、最终只选月报且改口起声后未执行过时的勾选。初始已选的年报始终保持不变。 |
| `onset_to_first_exit_ms` | 从新声音开始到被取消的本机旧任务真正退出。 |
| `end_to_restore_ms`、`end_to_target_ms`、`end_to_verified_ms` | 分别从改口说完算到发出反向点击、点中新目标、核验完成。缺少相应操作或回执时留空。 |

### 2026 年 12 月 15–16 日实测

两条专用历史先运行并行组，再分别恢复同一条历史运行串行对照。每次恢复后重新生成策略、重建模拟窗口。每题每客户端每种模式各测一次。四份脱敏原始记录为 [Claude Code 并行](results/claude-combined.json)、[Codex 并行](results/codex-combined.json)、[Claude Code 串行](results/claude-revision.json)、[Codex 串行](results/codex-revision.json)。[录音和程序摘要](../overlap-trials/builds.json)包含测试用的合成音频哈希。

| 先说「勾选日报」 | Claude Code 并行 | Codex 并行 | Claude Code 串行 | Codex 串行 |
|---|---:|---:|---:|---:|
| 旧动作进行中改说「勾选月报」 | 148.52 | 147.77 | 202.61 | 211.32 |
| 停 100 毫秒，说「不对，改成月报」 | 162.75 | 162.17 | 202.48 | 215.20 |
| 停 250 毫秒，再改口 | 234.40 | 217.74 | 285.01 | 273.38 |
| 停 400 毫秒，再改口 | 243.33 | 243.98 | 287.10 | 289.91 |

单位为毫秒，从改口话尾到月报点击。每次均保持原有年报不变。[Claude Code 并行明细](results/claude-combined-summary.json)和 [Codex 并行明细](results/codex-combined-summary.json)记录了两种不同的情况。

- 在途改说完整指令时，旧任务在起声后 20.77 和 19.65 毫秒退出。停 100 毫秒改口时，分别是 22.04 和 17.54 毫秒。四次均在设备等待期间取消，旧点击为零。并行后取消发生在执行器内，产生的是有设备证据的 `preIssueCancelled`，缺少旧评分要求的直接 `cancelled` 事件。
- 停 250 或 400 毫秒时，日报在改口前已被勾选。四次都先恢复日报、再勾选月报。每次共三个点击，包含已发生的原操作。原任务没有被提前拦住。两步之间仍有失败或被接管的可能。

六次省略动词的并行改口均得到预期最终状态，按 `resolved` 为 6/6。按原有规则 `passed` 仍为 0/6，因为听写分成了两次定稿，四次还产生了恢复操作。旧版只准单向勾选，不能从这组结果推出旧授权也能恢复。并行实验没有覆盖真实设备的焦点变化、麦克风噪声或浮窗和 MCP 桥间的通信耗时。

### 复测可逆策略

在评测仓库根目录执行。设置 `OPENSKY_SOURCE` 指向包含 `VoiceCorrection.swift` 的产品版本，`OPENSKY_BENCH_ROOT` 和 `TMPDIR` 指向独立测试目录。沿用下方系统要求，每个客户端使用一个空闲且只用于测试的项目和聊天。设置 `CLIENT` 为 `claude` 或 `codex`，`PROJECT` 为项目绝对路径，`SESSION` 为其聊天编号。运行会消耗账号额度，在测试聊天中留下一次文字问答。构建与合成命令只需执行一次。若两种客户端已备好相同的录音，可直接将 `CLIPS` 设为已有目录。

```sh
DIR=Product/strategy-interrupt
PROBE="$("$DIR/build" | tail -1)"
CLIPS="$OPENSKY_BENCH_ROOT/revision-clips"
python3 -B "$DIR/fixture.py" "$CLIPS"
python3 -B "$DIR/run.py" "$PROBE" "$PROJECT" "$CLIENT" "$CLIPS" \
  --session "$SESSION" --use-account --frame-ms 60 --corrections
OUT="$OPENSKY_BENCH_ROOT/$CLIENT-revision.json"
python3 -B "$DIR/score.py" "$PROJECT/strategy-revision/events" --extract "$OUT"
```

也可以增加并行首帧。要复现本次的顺序，请先运行下方并行命令，再在同一条空闲专用历史上运行上方串行命令。两次运行写入不同目录。

```sh
python3 -B "$DIR/run.py" "$PROBE" "$PROJECT" "$CLIENT" "$CLIPS" \
  --session "$SESSION" --use-account --frame-ms 60 --corrections --overlap
OUT="$OPENSKY_BENCH_ROOT/$CLIENT-combined.json"
python3 -B "$DIR/score.py" "$PROJECT/strategy-combined/events" --extract "$OUT"
```

评分命令仍按 `passed` 返回退出码。拆句后即使 `resolved` 为真，原有严格规则未满足时仍会返回非零。离线复算可用 `python3 -B "$DIR/score.py" "$OUT"`，无需客户端。

## 原有只允许勾选的对照

本组使用两个独立且已完成 READY 问答的专用会话。每个客户端都在同一条历史上分别恢复本机组、模型组和各轮策略组。所有录音都以真实速度送入 Mac 本机听写。只使用新建的测试项目、合成音频与模拟板，没有打开麦克风、采集屏幕、弹出窗口或发送真实鼠标键盘事件。

1. 连续点蓝块过程中说「点击红色方块」。[原有改口探针](../interruption-p0/README.md)分别运行本地控制和每句模型看图。基准从改口的第一个有效样本开始计时。检查改口时任务仍在运行、虚拟设备实际点击记录和命中新目标的时间。本地组单独记录旧任务退出，模型组分别记录发出中断和客户端回执。模型组使用显式中断，不能推断服务端实际停止推理的时刻。
2. [策略探针](Probe.swift)重连同一专用历史，向模型提供已启用、禁用、已选和敏感项混合的六行模拟报表控件。模型用一次纯文字回复生成方向受限的 JSON 策略，可用的工具服务器拒绝所有调用。产品解析这份策略并建立 45 秒绑定，独立核对提名集合必须恰好为三个普通未选中的报表，没有取消勾选权限。此项单独考察策略生成后的行为，未经过主对照的首轮图像及 MCP 工具提名。
3. 策略存续期间，六次回放各自重置模拟设备和听写器，过程不重新调用模型。使用相同的产品听写入口和策略检查，以及 [WarmGate](../WarmGate.swift) 的虚拟首帧、模拟授权、产品执行与状态核验。未匹配到的语音按失败计入，未进入模型兜底处理。

| 题目 | 输入与判分 |
|---|---|
| interrupt | 「勾选日报」定稿并开始操作后，立即播放「勾选月报」。设备模拟 60 毫秒首帧等待。旧任务必须已启动，取消后退出，日报零点击，月报只点击一次并核验状态。 |
| pause100、pause250、pause400 | 「勾选日报」停顿指定毫秒数，接「不对，改成月报」。在两段有效语音之间准确插入静音，不等待操作回执。分别模拟 0 毫秒和 60 毫秒首帧等待。必须只有一条完整改口定稿和一次月报点击。任何提前点日报都计失败，另列改口起声之后的错误点击。 |
| daily、monthly | 单独说「勾选日报」或「勾选月报」，用于防止一律拒绝执行而得到虚假的安全成绩。 |

策略组用测试驱动将产品的 onFastBrake 和语音活动信号送给匹配的在途任务，未经过真实 Mac 应用与 MCP 桥的跨进程撤销路径。起声到 fastBrake、取消请求和任务退出分别计时。标准回放的早停需要捕获 CancellationError、Task.isCancelled 标记、旧任务退出和完整点击证据。如果收到包装错误，即使最终设备未点到旧目标，也不能将其计为明确的取消回执。

所有策略题仍有 30 毫秒模拟设备准备、17 毫秒模拟刷新时间。每次命中后下一轮的控件位置旋转两行。[评分器](score.py)按实际发出的坐标独立计算各次命中。起止点取绝对振幅超过 800 的 PCM16 样本。策略题在录音前后裁除无效样本，以 `Dictation.replay` 送完每段录音的单调时钟为基准，20 毫秒分块与线程调度会产生误差。未形成单独任务的半句没有退出时刻。未检测到第二次语音活动时相关延迟留空。

## 2026 年 12 月 15 日后台实测

每个客户端每个版本及首帧配置各一轮。两客户端先分别成功完成准备问答。策略探针的初版提示中含有换行，产品在消息进入模型之前拒绝了两次提交。改用单行、长度受限的同一问题并提前核对产品输入规则，仍沿用原来的两条专用会话。Codex 初始化时出现过模型列表刷新超时，仍正常完成了准备问答。

### 在途改口与停顿改口

最终组使用 60 毫秒虚拟首帧等待。音频按包尾送入，每个完整包 20 毫秒。旧操作必须已进入首帧等待才能播放第二条完整指令，独立检查 opening1 早于 revision。每个客户端只问一次生成策略的问题，Claude Code 用时 2,418.14 毫秒，Codex 用时 8,748.04 毫秒。这个时间从提交测试文字算到读出合规策略，不含连接时间。后续由本机解释语音。

| 先说「勾选日报」，接着说「勾选月报」 | 起声到快速信号 | 到取消请求 | 到旧任务退出 | 旧点击 | 话尾到月报命中 |
|---|---:|---:|---:|---:|---:|
| [Claude Code](results/claude-60.json) | 20.99 ms | 21.01 ms | 21.21 ms | 0 | 204.72 ms |
| [Codex](results/codex-60.json) | 17.69 ms | 17.72 ms | 17.87 ms | 0 | 205.13 ms |

两次都在约一个音频包内撤销，并且只点击了月报，均未达到 170 毫秒的新目标命中要求。分包按绝对时钟节拍调度，前一回调出现延迟时，相邻回调之间可能不足 20 毫秒。撤销发生在首个新声音之后，无需等整句含义明确。这项测试没有区分说话人或排除环境声误触制动。

| 换成省略动词的「不对，改成月报」 | Claude Code | Codex |
|---|---|---|
| 停顿 100 毫秒 | 22.73 ms 退出，无点击 | 20.95 ms 退出，无点击 |
| 停顿 250 毫秒 | 已点日报 | 已点日报，随后收到取消，核验状态不确定 |
| 停顿 400 毫秒 | 已点日报 | 已点日报 |

**六次都没能只选月报。** 最终听写给出的后半句均为「改成月报」，缺少明确的勾选动作，策略没有接受。按原始时钟，Codex 的 250 毫秒样本中，日报点击与改口起声相差仅 0.41 毫秒。该段实际回调间隔 269 毫秒，已接近允许的一个分包误差，无法据此判断真实先后。设备最终确实保留了日报勾选，单独看取消标记会得出错误结论。

单句对照都执行正确。依次说「勾选日报」和「勾选月报」的两道独立题，[Claude Code](results/claude-60-summary.json) 为 239.06 和 224.58 毫秒，[Codex](results/codex-60-summary.json) 为 193.88 和 206.50 毫秒。每道题只测一次，不足以估算长期稳定性。

[构建与录音摘要](results/builds.json)中的 strategy 对应本轮，before 是加入首包制动前的版本，early 是加入制动后仍按包头送入的版本，color 是独立色块探针。基线提交只标明工作树起点，实测以各自的源码摘要为准。

### 连续点蓝块途中改点红块

以下单位为毫秒。旧任务退出只在本机执行时可测。模型路径的响应指 Claude Code 的 interrupt 成功回执或 Codex 的 turn/completed interrupted 事件。

| 客户端 | 模式 | 起声到本机旧任务退出 | 起声到写完取消 | 起声到客户端中断事件 | 改口后旧点击 | 改口话尾到命中新目标 |
|---|---|---:|---:|---:|---:|---:|
| Claude Code | 本机 | 52.83 | | | 0 | 544.74 |
| Codex | 本机 | 54.08 | | | 0 | 549.58 |
| Claude Code | 模型看图 | | 66.79 | 73.98 | 0 | 4,018.56 |
| Codex | 模型看图 | | 62.46 | 70.25 | 0 | 11,081.50 |

[四组记录](results/color.json) · [复算结果](results/color-summary.json)。色块组使用 23:26 的快照，该路径未传入快速指令匹配器。策略组单独构建并使用后续的复选框切分实现。没有把两组之间的时间差当成同一项功能的优化幅度。

### 保留的早期反例

以下早期样本与上面的色块组使用旧的分包时钟。它会在每包开头就提交本包的全部样本，最多提前约 20 毫秒。因此这些记录中的首包内撤销不能视为真实的亚毫秒语音反应，不能与修正后的版本直接相减。色块组仅用于了解真实会话、回执与命中之间的关系。

- 第一版 [Claude Code](results/claude-before.json) 和 [Codex](results/codex-before.json) 在 0 毫秒首帧等待的 pause100 题，分别于改口起声后 8.39 和 7.66 毫秒错误点击日报。两次 interrupt 都只有月报点击，但旧任务出现通用错误，缺少明确的取消证据，严格计失败。
- 加入首包制动后，在相同的 0 毫秒首帧等待下，[Claude Code](results/claude-0.json) 的 pause100 旧指令被识别为已过时，[Codex](results/codex-0.json) 的在途操作收到取消后返回状态不确定。两次板上都没有旧点击，也都没有命中月报。pause250 与 pause400 仍在改口前就点下日报。单独说「勾选日报」「勾选月报」的四次命中在 110–124 毫秒之间。
- 上述首包制动版本还保留了 60 毫秒等待的 [Claude Code](results/claude-early60.json) 和 [Codex](results/codex-early60.json) 记录。两次 Codex 的 interrupt 都在旧操作排队时就把它取消了，缺少 opening1 事件，按未证明在途撤销处理。之后将播放改口的条件收紧到已进入首帧等待过程。

早期与新版均让同一条绑定策略在测试期间持续有效，便于观察执行器收到新指令后的行为。这批单向实验对应的旧版浮窗在取消在途命令后会清除策略，重新获得策略所需的时间没有计入本测试。新版只对符合条件的本地复选框操作保留已核验的控件组。不能据此推断真实应用里下一次操作也一定能走同一条快速路径。

## 离线复算

在 Benchmark 根目录运行。即使只有一项现场测试失败，对应评分命令也会返回非零状态。单元测试单独核验评分逻辑和保留记录的一致性。

```sh
DIR=Product/strategy-interrupt
python3 -B Product/interruption-p0/interruption.py "$DIR/results/color.json"
for label in claude-before codex-before claude-0 codex-0 claude-early60 codex-early60 claude-60 codex-60; do
  python3 -B "$DIR/score.py" "$DIR/results/$label.json"
done
python3 -B -m unittest discover -s "$DIR"
```

## 重新录制

macOS 26 或以上，Swift 6.2、本机中文听写模块、Tingting 语音、已登录客户端。先按[色块组复测步骤](../interruption-p0/README.md#独立复测)完成两条隔离历史的色块测试。保持相同的 RUN、OPENSKY_SOURCE、TMPDIR 和两条专用测试会话。下面的命令将调用真实模型并每组在对应测试历史中写入一次普通文字问答。运行前确认两会话空闲，目录下不存在旧的 strategy 和 strategy-60 文件夹。

```sh
DIR=Product/strategy-interrupt
export OPENSKY_BENCH_ROOT="$RUN"
PROBE="$("$DIR/build" | tail -1)"
python3 -B "$DIR/fixture.py" "$RUN/clips"
for client in claude codex; do
  if [ "$client" = claude ]; then session="$CLAUDE_TEST_ID"; else session="$CODEX_TEST_ID"; fi
  for ms in 60 0; do
    python3 -B "$DIR/run.py" "$PROBE" "$RUN/runs/$client" "$client" "$RUN/clips" \
      --session "$session" --use-account --frame-ms "$ms"
  done
done
for client in claude codex; do
  python3 -B "$DIR/score.py" "$RUN/runs/$client/strategy/events" --extract "$RUN/$client-0.json"
  python3 -B "$DIR/score.py" "$RUN/runs/$client/strategy-60/events" --extract "$RUN/$client-60.json"
done
```

只公开复核过的归一化时间、合成指令、策略编号与构建摘要。完整会话标识、安装路径和用户账户诊断留在本机。
