# 实测语音指令和中途改口

2026-12-15 · macOS 27.0.1 arm64 · 两种中文合成声音，每种三档语速。用真实客户端、已有测试会话和内存里的色块板，未采集桌面或麦克风，未向系统发出点击。每题先说“连续点击蓝色方块”，首次命中后立即改说“点击红色方块”。蓝块每次命中后移动。

## 结果

单位为毫秒，取通过轮次的中位数。首次命中从第一句末尾起算，取消从第二句开头起算，改点从第二句末尾起算。连接时间另计。空白表示没有相应的测量。

| 连接和执行方式 | 通过 | 首次命中 | 发出取消 | 观察到取消完成 | 改点红块 | 改口后多点蓝块总数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Code 会话，本机执行 | 6/6 | 619 | | | 511 | 0 |
| Codex 会话，本机执行 | 6/6 | 621 | | | 509 | 0 |
| Claude Code 2.1.326，模型看图 | 6/6 | 11,371 | 763 | 1,443 | 6,515 | 0 |
| Codex 0.169.0，模型看图 | 6/6 | 20,579 | 542 | 1,427 | 9,230 | 0 |

两组本机执行从第一句说完到听写稳定约 580 毫秒，随后约 35 毫秒命中。模型组还要等客户端、网络、推理和多轮工具调用。Claude Code 首次请求测试板的中位数为 6,091 毫秒，首次发出点击为 11,338 毫秒。Codex 首次请求测试板为 14,403 毫秒，首次发出点击为 20,545 毫秒。

听到新声音约需 60 毫秒。本机回放此时调用停止。模型组在未授权真实桌面的条件下，等待语音识别产生文字后再中断。每轮在首次命中后开始改口，未验证第二次点击恰好已在途的情况。不能用零次多点推断任意情况下都能立即停住。

## 样本与失败

- [0.8.4 全组](model-084.csv) 使用 [2de599f](https://github.com/Nexting-ai/open-skydive/tree/2de599f)。Claude Code 完成 6 轮。Codex 0/6，重连后未可靠找到本轮工具。[仅明确工具名称的诊断组](codex-dispatch.csv) 仍为 0/6，观察到客户端拒绝需要审批的工具调用。
- [0.8.5 Codex 复测](codex-085.csv) 使用 [d82d0a4](https://github.com/Nexting-ai/open-skydive/tree/d82d0a4) 和另一条专用会话。仅当前桥接工具按清单允许调用。[0.8.5 本机执行](local-085.csv) 用同一构建连接原来的两条专用会话。两个产品版本的 Claude Code 协议、语音前端和执行器源码相同。复测时间和会话历史不同，无法单独估算改动对速度的贡献。
- Cursor Agent 与 OpenCode 各连接 6 次，均未命中首个目标。OpenCode 有取图记录。Gemini CLI 因缺少可用的 API 配置未建立连接，后 5 题未运行。三者都走新建 ACP 会话。失败不记为零毫秒。
- 官方 [ChatGPT Skydive](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) 未测。没有找到可向该客户端注入相同音频和内存画面的受支持接口。可见桌面测试不在此次范围内。

## 方法与限制

从产品源码编译独立驱动，调用浮窗选择逻辑和真实客户端连接。每题重连一次，核对会话所属目录，再按实时速度送入本机听写。蓝块和红块用不同的图像编码和同样的几何位置分别呈现给本机和模型。设备模拟约 30 毫秒的焦点等待。各客户端有并行运行，结果含机器负载、服务状态和历史上下文影响。每种声音和语速组合仅测一次。

- 模型组给识别文字加相同的测试板说明，强制走模型。只给它一个虚拟 MCP 设备。记录取图、点击请求、命中和拒绝。通过需两轮指令完成、改口时旧任务仍在进行、观察到中断和结束、蓝红各命中一次且没有错误操作。每段播放后最多等待约 55 秒。
- 本机组保持真实会话在线，直接调用产品的 SessionAction、SessionExecutor 和 LiveLoop。回放程序负责连接语音活动与停止操作，检查未提交模型请求。未经过真实前台应用和桌面权限检查。只代表支持的简单口令。
- 计时用 Mac 开机时钟。语音边界取自 [语料清单](../../Nexting-Voice/manifest.json)，精度受 20 毫秒分块限制。首轮时钟校准和缺少末尾静音导致提前退出的一轮本机试跑不计入正式成绩。修正后全量重跑。
- CSV 中 connect_ms 为连接等待，start_tool_ms 为首个取图请求，first_action_ms 为首个点击请求，blue_ms 和 red_ms 为命中，blue_text_ms 和 red_text_ms 为听写稳定。voice_gate_ms 为检测到声音，cancel_request_ms 为驱动观察到中断请求，cancel_observed_ms 是首次观察到客户端不再等待中断的时间上界。后者受音频回放轮询间隔影响。没有采集真实鼠标事件。

## 复现

在仓库根目录执行。需要 macOS 26 或以上、本机中文听写和对应的系统语音。构建和生成语料无需模型账号。默认的离线检查仍为 `./check-product`。

```sh
export OPENSKY_SOURCE=/path/to/open-skydive
./check-product --build-live
python3 Nexting-Voice/generate.py --reference /path/to/new-samples
python3 -B -m unittest discover -s Product
```

付费测试会向真实客户端提交指令和合成图片，写入测试会话历史。仅使用可信任的构建和干净的专用测试目录。在 `runs/codex` 和 `runs/claude` 中分别用对应客户端新建一条空白测试会话，完成一次简短问答后退出。将下方变量替换为构建输出最后一行的路径、样本目录和对应测试会话 UUID。每个输出目录仅能使用一次。

```sh
python3 -B Product/live_cases.py "$PROBE" codex runs/codex "$SAMPLES" --session "$CODEX_TEST_ID" --use-account
python3 -B Product/live_cases.py "$PROBE" claude runs/claude "$SAMPLES" --session "$CLAUDE_TEST_ID" --use-account
python3 -B Product/live_cases.py "$PROBE" codex runs/codex "$SAMPLES" --session "$CODEX_TEST_ID" --use-account --connected-local
python3 -B Product/live_cases.py "$PROBE" claude runs/claude "$SAMPLES" --session "$CLAUDE_TEST_ID" --use-account --connected-local
python3 -B Product/live_score.py runs
python3 -B Product/live_score.py runs --local
```

其他客户端可使用 `cursor-agent`、`opencode` 或 `gemini` 和对应的独立目录，省略 `--session`。原始日志可能包含本地信息，公开数据仅保留状态、耗时和计数。
