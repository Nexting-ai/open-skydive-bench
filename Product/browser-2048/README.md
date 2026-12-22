# Claude Code 和 Codex 玩 2048，六步要等多久？

[继续玩一分钟，六步之后会卡吗？](MINUTE.md) 后台探针在每组后给测试网页新的按键额度，六局中 90 次换组都等了 1 秒以上。见[按键时间轴](minute-timeline.svg)和[插话记录](MINUTE.md#插话能否拦住旧动作)。

**一次看图规划六个方向键，能把相邻按键间隔压到约 0.11 秒。** 让 Agent 每走一步重新看图，间隔就要 2.5 至 3.2 秒。等 Agent 打开测试网页时，从说完到首键需要约 11 至 12 秒。提前打开网页并把截图和语音指令一起交给 Agent，成功局中位数降到约 4.75 至 6 秒，6 局中有 2 局没等到首帧。

[逐轮记录](results/) · [计分结果](summary.json) · [浏览器测量方法](DRIVER.md) · [离线计分器](score.py)

[提前准备首帧](#提前准备首帧) · [语音打断](VOICE_STOP.md)

## 逐步和批量对照

每局用同一段合成语音发出一次请求，“玩一下二零四八，连续走六步，尽量合并数字。”两种客户端各跑 3 局批量、1 局单步，另做 1 次本地接管检查。9 组记录均通过协议校验。表中耗时为中位数，按键间隔汇总同组所有相邻按键。各列独立取中位数，不能直接相加。

| 客户端 | 方式 | 局数 | 说完到首次派发 | 首图到首次派发 | 相邻按键间隔 | ≤ 170 ms 的间隔 | 有效移动 / 按键 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Code | 逐步看图 | 1 | 8.55 秒 | 2.51 秒 | 2540.9 ms | 0/5 | 6/6 |
| Claude Code | 一次规划六步 | 3 | 11.15 秒 | 2.62 秒 | 108.2 ms | 15/15 | 9/18 |
| Codex | 逐步看图 | 1 | 13.33 秒 | 2.56 秒 | 3169.7 ms | 0/5 | 6/6 |
| Codex | 一次规划六步 | 3 | 12.04 秒 | 3.28 秒 | 107.3 ms | 15/15 | 18/18 |

从首键派发到末键派发，Claude Code 从 14.50 秒缩短到 0.56 秒，Codex 从 15.54 秒缩短到 0.54 秒。这里包含五个间隔，未计入第一步等待。

批量组最慢的按键间隔为 Claude Code 137.2 ms、Codex 110.3 ms。Claude Code 三局分别推算出 5、2、2 次有效移动，得分 12、12、4。Codex 三局各有 6 次有效移动，得分 20、12、16。单步组分别得 24 分和 16 分。网站随机生成初始布局和后续方块，各局难度不同，样本也很少，分数不足以给模型排名。

[接管检查](results/stop01/bridge.jsonl) 在执行器收到第二键的回执后，直接模拟用户接管。0.881 ms 后记录取消，余下四键均未派发。这里没有 Agent 或语音输入，未覆盖真人说“停”、听写、改口识别和系统检测接管的时间。

[另外 5 轮回放“停下”](VOICE_STOP.md)将本机语音活动检测直接接到执行器。第 2 键刚派发后开始回放，检测到发声的中位时间 60.5 ms，确认取消 97.0 ms，5 轮均未在发声后新增派发。没有测量完整 Agent 会话、真人在临近下一键时插话或自然改口后的新任务。

## 提前准备首帧

这个追加实验把网页加载移到语音前。真实客户端先连接工具，后台浏览器打开一个新棋盘，再以原速回放同一段音频。听写定稿时，用产品的附图接口把这张图和一次性画面编号一起交给 Agent。每局只允许一组六键。页面在等待期间没有人为操作。模型提示里也增加了避免在角落反复卡住的建议。网页布局随机，两个条件的模型指令不同，不能把全部变化归因于预热。

| 客户端 | 计划局完成 | 连接到页面就绪 | 说完到首键派发 | 附图到首键派发 | 相邻按键间隔 | 推算有效步数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude Code | 2/3 | 10.71 秒 | 4.75 秒 | 4.14 秒 | 106.9 ms | 12/12 |
| Codex | 2/3 | 14.73 秒 | 6.00 秒 | 5.45 秒 | 106.7 ms | 12/12 |

以上均为完成局中位数。准备时间包含启动客户端和等待首图，这些时间发生在放音之前。四局的 20 个按键间隔都在 170 ms 内。首键等待还包括约 0.55 到 0.60 秒的听写收尾。附图到首键的时间包括客户端、模型服务和工具往返，无法进一步把它全算作模型计算时间。正式应用在已有页面收到看屏指令时才按授权准备画面。这个实验把游戏页面和首图预先备好，不能代表从空白桌面启动 Chrome 的耗时。

- [Claude Code 第 2 局](prepared-results/claude-prepared02/) 和 [Codex 第 3 局](prepared-results/codex-prepared03/) 都记录了开始准备，未在 75 秒内交付可用首帧。没有开始放音或发键。记录不足以进一步区分网页、驱动和工具进程故障。
- 另补测各一局，均单列在 `extra_trials`，不替换以上失败。[Claude Code 补测](prepared-results/claude-prepared04/) 从说完到首键 4.13 秒，推算 6 步有效，得 16 分。[Codex 补测](prepared-results/codex-prepared04/) 得到了网页首图和最终听写，但没有附图回执，工具拒绝了请求，零按键。

[原始记录](prepared-results/) · [预热组结果](prepared-summary.json) · [计分器](score_prepared.py)

## 测到了什么

1. [运行器](run.py) 用 macOS 的 Tingting 合成普通话，裁掉尾部静音，将 24 kHz 单声道音频交给产品听写。每局新建一个真实 Claude Code 或 Codex 临时会话，连接就绪后开始回放。连接时间单列。没有使用真人麦克风，也没有恢复用户已有聊天。
2. [探针](BrowserProbe.swift) 在听写稳定后，把识别文本和本轮操作要求发给选定客户端。客户端通过 OpenSkydive 工具启动浏览器，看到游戏区域截图。单步组每次只能提交一个方向键，等下一张稳定截图后再决定。批量组一次提交六个方向键，执行期间无需模型逐键重新推理。
3. [浏览器驱动](driver.cjs) 用独立的无界面 Chromium 访问 [play2048.co](https://play2048.co/)，通过 Playwright 操作网页。浏览器记录匹配方向的可信按键事件，评测器读取画布和可见分数。无需占用桌面或接管系统键盘。测试没有计入在桌面上找应用、打开 Chrome、处理系统授权的时间。
4. 每次语音只要求一组操作。**170 ms 在这里仅用于统计相邻按键的间隔**。这份结果不能说明连续第二、第三、第四句都能在 170 ms 内得到响应，也没有与官方 Skydive 同机对跑。

### 怎么读时间

- `audio_end_to_first_dispatch_ms` 从回放到达语音末尾算到首次派发，保留听写收尾、Agent 发起工具调用、网站加载、首帧和看图决策等待。批量组说完到首图就用了 8.52 秒和 8.77 秒。派发时浏览器还没有返回按键回执。
- `observation_to_first_dispatch_ms` 从首张稳定截图备妥算到首次派发，包含工具传输和模型决策。`inter_dispatch_ms` 是主机连续派发的间隔。
- `browser_inter_key_ms` 由同一网页的相邻 `browser_key_ms` 相减得到。网页时钟独立于主机时钟。`keydown` 日志行的主机时间是驱动返回的时间，不能当作浏览器收到按键的时间。

### 怎么判断真的走了几步

一键可能没有改变棋盘。前一键的动画也可能延续到下一键，单看像素变化会高估有效移动。计分器对比每次工具调用前后的稳定棋盘和分数，按 2048 每次有效移动生成一个 2 或 4 的规则推算步数。

设棋盘所有方块之和为 S，所有非空方块 v 的 `v × (log₂(v) − 1)` 之和为 E。合并时 S 不变，E 的增量等于得分增量。新生的 2 只给 S 加 2，新生的 4 给 S 和 E 各加 4。因此新生 4 的数量为 `(ΔE − Δ得分) / 4`，新生 2 的数量为 `(ΔS − 4 × 新生4数量) / 2`。两者相加得到 `effective_moves`。批量组只能推算整批有效步数，无法定位具体哪一键无效。

## 离线复算

从评测仓库根目录进入本目录。只需 Python 3 标准库，无需账号、麦克风、浏览器或网络。

```sh
cd Product/browser-2048
python3 -B -m unittest -v test_score.py test_prepared.py test_voice_stop.py
python3 -B score.py results
python3 -B score_prepared.py prepared-results
python3 -B voice_stop.py voice-stop-results
```

每轮用 `voice.jsonl` 记录语音阶段，用 `bridge.jsonl` 记录工具、按键和棋盘。接管检查无需语音日志。`digests.json` 用于对照运行文件的 SHA-256。计分器输出逐轮 `trials` 和分组 `groups`。缺失、拒绝、顺序错误、计划不符或棋盘与得分矛盾的轮次保留为失败，不计入成功耗时分布。额外尝试列在 `extra_trials`，不能替换计划内的失败。

## 在自己的 Mac 上重跑

以下命令仍在 `Product/browser-2048` 执行。需要 macOS 26、本机中文听写资源、Tingting 语音、Swift 工具链、Python 3 和 Node.js。准备一份包含 `NavigationPlan`、`AgentAccess.navigate` 的 [OpenSkydive 源码](https://github.com/Nexting-ai/open-skydive/tree/ea62bd48c41739b0e80d9c68d751feb9d68d1a80)。测试是在这次开发过程中分阶段运行的，探针和提示有调整，各次实际使用的文件哈希见每局的 `digests.json`。下面假定两个仓库并排放置。

先按[驱动说明](DRIVER.md)配置 Playwright Core 和无界面 Chromium。请将 `NODE_PATH` 指向包含 `playwright-core` 的绝对路径，方便复制到临时目录的驱动找到依赖。若使用自备的 Chromium Headless Shell，请设置 `OPEN_SKYDIVE_HEADLESS_SHELL` 为可执行文件的绝对路径。

```sh
export OPENSKY_SOURCE="$(cd ../../../open-skydive && pwd)"
export OPENSKY_BENCH_ROOT="$(mktemp -d)"
base="$OPENSKY_BENCH_ROOT"
./build
python3 -B run.py audio "$base/audio"
python3 -B run.py stop "$base/stop01" --probe "$base/BrowserProbe"
```

以上接管检查会访问游戏网站，无需模型账号。下面的八局会启动已安装且登录的 `claude` 和 `codex`，把识别文本和游戏截图发送给相应服务，**会消耗账号额度**。在同一终端执行。保留失败目录，重跑整套时更换临时目录。

```sh
for client in claude codex; do
  for trial in batch01 batch02 batch03 single01; do
    mode="${trial%??}"
    python3 -B run.py "$mode" "$base/$client-$trial" \
      --probe "$base/BrowserProbe" --audio "$base/audio" \
      --client "$client" --use-account || echo "Failed $client-$trial" >&2
  done
done
python3 -B score.py "$base" > "$base/summary.json"
```

若另行运行预热组，在上面的终端使用同一份音频和探针。此操作额外使用六个真实会话。各组与补测目录分开保存。

```sh
mkdir "$base/prepared-results"
for client in claude codex; do
  for index in 01 02 03; do
    python3 -B run.py prepared "$base/prepared-results/$client-prepared$index" \
      --probe "$base/BrowserProbe" --audio "$base/audio" \
      --client "$client" --use-account || echo "Failed $client-$index" >&2
  done
done
python3 -B score_prepared.py "$base/prepared-results" > "$base/prepared-summary.json"
```

保留原始记录供本机核对。不要直接发布整个临时目录，里面包含本机路径、运行日志、语音文件和二进制程序。网页布局、浏览器版本、模型服务和本机听写资源都可能影响复测结果。
