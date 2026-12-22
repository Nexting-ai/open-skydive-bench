# 悬浮条与 Agent 连接回归

[交互验收与后台原页实测](interaction/UX.zh-CN.md)把“先别点”“现在点一次”“只改出错那一栏”和“做到一半喊停”变成能查网页事件的题。查看[真实会话、失误与重试记录](interaction/README.md)。

[连续四句中文的分段计时](direct-realtime/README.md)使用开源听写模块、同一张合成图片和虚拟点击。每条路径各三组。第二到第四句中位数为 Claude Code 1651 毫秒、Codex 2850 毫秒、本机固定词表 92 毫秒。两款客户端各 9 次都超过了 170 毫秒目标。

[直连 Realtime 与独立 Swift 宿主](direct-realtime/README.md) 通过 SwiftPM 引用开源控制器。每点一次刷新随机目标，区分第六步到第七步与其他步的耗时。已发布的数据来自本机 JPEG 检测和虚拟设备，真实模型需要另测。

[玩一分钟，第七键要等多久？](browser-2048/MINUTE.md) 六局共 90 次换组，每次都等了 1 秒以上，中位 3.04 秒。另测组内和组间说“停下”能否拦住旧操作。只有隔离的测试网页会在每组后补充按键额度。

[后台实测 2048 连续操作](browser-2048/README.md) 对比 Claude Code 和 Codex 逐步看图与一次规划六步。批量按键间隔中位数约 107 至 108 毫秒，含网页加载时说完到首次派发仍需 11 至 12 秒。提前准备首图的六局中完成了四局，首键中位等待约 4.75 至 6 秒。另列有效步数与[语音打断实测](browser-2048/VOICE_STOP.md)。

[并行首帧与改口实测](overlap-trials/README.md) 包含两种客户端各五组连续语音的成绩、修正点击的完整记录和可选的手动练习窗口。

[三组语音策略实测](strategy-results/README.md) 用相同录音比较断开 Agent、首句生成策略、逐句在线决策。包含按固定间隔继续讲话、去掉模拟首帧等待的对照和[在途改口](strategy-interrupt/README.md)。

[后台操作、改口撤销与回执](verified-plan/README.md) 检查撤销后还有没有旧点击、列表重排和未核验的结果。[真实会话对照](verified-plan/sessions/README.md) 分开计算模型选目标、设备执行、回执查询和复用控件的时间。

[连续说话、追加和改口](stream-turns.md) 用真实 Codex 与 Claude Code 会话做两组对照。第一组在工具等待时改口，第二组按固定间隔连续说话，记录每一句进入当前轮还是新一轮，以及最终回答。[实测与失败样本](stream-results/README.md)。

[同一会话连续四句语音](warm-turns.md) 分开测首次连接、听写、模型等待和虚拟点击，并可对照模型选定控件后的本地执行。[查看实测与失败样本](warm-results/README.md)。

[列表重排、图标追踪与语音改口](policies/README.md) 让真实 Claude Code 和 Codex 会话自行选择操作，分开记录首次决策与后续点击。

[首图、换图与三步操作实测](live-frames/README.md) 将模型规划时间、改口打断和计划内的模拟执行间隔分开报告。

[真实 Agent 的快速操作对照](agent-decisions/README.md) 在默认和快速两种模式下测移动蓝块、加号辨认和语音改口。每次点击的位置由会话里的模型选择。

[170 毫秒目标验证](latency/README.md) 分开测量视觉反应和说完话到首次命中，并记录改口前抢点。

[真实会话对照测试](live-results/README.md) 记录了语音到首次命中、改口后取消和改点的耗时，包含未通过的轮次。全程使用内存测试板。

[OpenSkydive 0.8.0 会话实测](session-results/README.md)。在评测仓库根目录用 `./check-product --simulate` 跑无窗口的合成会话，`--grid` 跑 16 × 16 蓝块，`--sessions` 跑系统听写与真实窗口点击。后两项单独运行，需要 NextingRealtime。会话来自合成文件，检查范围包括浮窗选择、系统听写、分句、本机目标识别与执行器，未向真实客户端发送聊天。检测到接管时停止真实窗口语音组。

## 历史回归

在评测仓库根目录运行 `./check-product`。本轮验证使用 [OpenSkydive 0.7.4 · 98eaa3c](https://github.com/Nexting-ai/open-skydive/tree/98eaa3cbdce3c7167a2c5f021bfbc4889a881a6f)，49 组检查通过。默认不打开面板、不开麦、不采集桌面、不发送鼠标键盘事件、不启动外部 Agent。只给本轮启动的 OpenSkydive 子进程发送测试消息。输出目录见命令首行。项目主入口和客户端配置保持原样。

## 默认用例

- 用合成的 Nexting 会话行检查来源电脑、原生会话编号、选择时不开麦或授权，以及记录消失后的拒绝行为。
- 从同一份源码副本构建真实 OpenSkydive 和测试驱动。客户端由本机脚本模拟，每个连接单独启动真实的 OpenSkydive --mcp。覆盖两个同名 Codex 连接，以及 Claude Code、Gemini CLI、Cursor Agent、OpenCode 和未知客户端。名称只是测试输入，不代表这些客户端已安装、登录或通过真实服务验证。
- 每条连接检查握手、工具清单、状态、未授权观察与操作、空任务、停止后连接号稳定。检查虚拟便签和断线重连。连接号只标识工具连接，多个聊天可能共用同一连接。
- 使用真实 AgentDirectory 的状态查询读取本轮 PID，并把返回的 AgentPeer 输入真实目录的 sync。核对状态工具与悬浮条使用的编号一致。检查固定选择、多连接排序、断开清理和旧客户端 PID 降级。待授权状态由内存样本注入，避免弹出授权框。没有测试真实客户端的安装和自动发现。
- 通过 NSHostingView 在内存渲染项目的 BarSurface，检查尺寸并生成 idle.png、selected.png、connected.png 和 pending.png。白色底图用于核对内容。系统玻璃材质、实际鼠标交互、真实权限对话框另行验证。check.log 中每个 PASS 表示一个检查组，进程非零退出表示本次未通过。
- 完整离线回归在本地补齐音频后运行 `Dataset-v1/replay ../open-skydive`，另核对 Dataset-v1 数据完整性和实际会话控制器的语音回放。数据缺失时不将未运行的步骤记为通过。

## 单独运行语音与实际点击

`./check-product --voice` 是显式选择的设备测试。只显示红蓝色块目标，使用预录的合成口令，不打开控制面板或麦克风。需要已有的 NextingRealtime、带 sherpa-onnx 2.0.4 和 numpy 的 Python、中文流式模型目录、12 段 24 kHz 单声道 PCM16 小端音频。通过 OPENSKY_NEXTING、OPENSKY_ASR_PYTHON、OPENSKY_ASR_MODEL、OPENSKY_VOICE_SAMPLES 指向这些本机依赖。模型与私有运行时不随测试发布。

每组按实时速度先送入连续点击蓝色方块，再送入点击红色方块。使用产品的 VoiceActivity、RealtimeConversation、LiveLoop 和测试专用的 Nexting 窗口执行适配器。目标进程独立上报鼠标按下事件。核对旧操作确实在准备下一步、收到新语音后取消、只命中一次蓝色和一次红色、未多投递。重复操作之间刻意留出 450 ms。声音边界以 20 ms 块内任一样本绝对幅度超过 800 估算。失败和中断保留在 voice.csv。

该设备测试只评估固定口令的执行和改口。它不会将默认 Agent 会话切换成颜色识别器，也不代表真人、通用模型或任意应用的延迟。
