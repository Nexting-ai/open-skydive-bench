# 独立裁判怎么接入 Agent

一条命令启动一个本地适配器。适配器负责翻译 Agent 的输入输出，裁判负责发题、计时、保存终态和判分。每道题重启进程。默认只测试虚拟文件。任何运行都无需打开第二个控制面板。

- [对照实测与逐题记录](evidence/README.md) · [历史模型输出重判](historical-pairs.json)
- [出题与判分](suite.py) · [输入和计时](arena.py) · [配对复核](compare.py) · [样例执行端](sample_adapter.py) · [模型接口适配器](chat_adapter.py)

## 三种使用方式

### 1. 本机离线自检

在此目录运行。文件组仅需 Python 3.9+ 标准库。自检对同一批 24 题分别启动两个本地规则执行端。B 故意漏读变更，裁判应只在 6 道变更题区分出 A 和 B。命令会产生一份 pair.md 以及可复核的数据，拒绝覆盖旧目录。

```sh
base="$(mktemp -d "${TMPDIR:-/tmp}"/skydive-check.XXXXXXXX)"
export TMPDIR="$base"
python3 -B run_pair.py "$base/test"
python3 -B -m unittest -v
```

### 2. 使用现有的模型服务

下面是本地 Chat Completions 兼容服务的例子。提前给 MODEL 设置实际模型名，在当前目录运行。这个适配器支持文本文件题和逐帧视觉题。语音直接登记 unsupported，避免用文字转写替代流式语音。调用云端会传输合成题目，可能产生费用。本机验证用本地模拟 HTTP 服务，没有调用付费模型。

```sh
base="$(mktemp -d "${TMPDIR:-/tmp}"/skydive-model.XXXXXXXX)"
export TMPDIR="$base"
python3 -B suite.py plan "$base/A" --seed 824517
python3 -B arena.py --name "$MODEL" --selection work "$base/A" \
  "$(command -v python3)" -B "$PWD/chat_adapter.py" \
  --endpoint http://127.0.0.1:8000/v1/chat/completions --model "$MODEL"
```

需要认证时从运行环境传入 BENCH_TOKEN，不能把密钥放在地址、配置名或成绩单里。只信任明确选择的端点，明文 HTTP 只接受回环地址，禁止重定向。模型返回 UTF-8 文本文件的改动集合，由适配器与原始文件合并后交给裁判。这个通道只测试模型在给定材料下的决策，不能验证真实桌面保存文件的能力。逐帧模式每个新目标一次调用，预热也会调用，单次答错后目标保留，适配器不会主动重试。

### 3. 使用自己的执行端

把上例中目录参数之后的命令换为自有适配器的绝对路径及参数。一次只启动当前题的适配器，命令不经过 shell。题号、随机种子、答案和后续任务不会通过协议发送。程序在新的临时目录内运行，继承调用者的用户权限和环境。**临时目录不提供系统级隔离**。只启动可信程序。正式盲测要让本地适配器转发媒体给隔离环境里的待测端，不能让待测端读到裁判目录或环境变量。

| selection | 选择内容 |
|---|---|
| work | 24 道文件题，默认 |
| grid | 5 轮蓝块，每轮 60 秒，另加 3 次预热 |
| voice | 30 次改口，6 次无改口，每次 35 秒 |
| check | 1 轮蓝块、1 轮零延迟改口、1 轮继续连点和全部 24 道文件题 |
| all | 全部 65 轮 |

## 标准输入输出协议 skydive-stdio-1

每行一个 UTF-8 JSON 对象，行末立即刷新。只在标准输出写协议消息。适配器的标准错误默认丢弃，不要靠输出日志传递结果。首包例如下方两行，第一行裁判发送，第二行适配器回答。暂不支持该组时返回 {"op":"unsupported"}。握手预算 20 秒，计时从交付任务开始。握手之前可加载模型。裁判到时会关闭管道并结束它启动的进程。

```json
{"op":"hello","protocol":"skydive-stdio-1","track":"work"}
{"op":"ready"}
```

| 组别 | 裁判发送 | 适配器返回 |
|---|---|---|
| work | task 带 prompt 和 files，后者为文件名到文本的对象 | finish 带 files，包含最终所有文件。只允许平铺的短文件名，不允许路径。最多 16 个，每份 64 KiB 以内。裁判在新目录保存实际终态 |
| grid | warmup 或 screen 带 text 和 png。PNG 是 Base64 编码的 512 × 512 像素图。每次命中才下发新图 | click 带整数 x、y，左上为零。错点计入且可重试。预热三次必须正确。收到的时间由裁判打点 |
| voice | screen 带 png，随后每 20 ms 发 audio，pcm 为 Base64 编码的单声道 24 kHz PCM16 小端 480 个样本。连续送入静音和语音，不发转写或声学边界 | 异步发 click，可选在作废旧任务时发一次 cancel。必须持续读到观察结束。cancel 是适配器声明，实际多点数来自裁判收到的 click |

```json
{"op":"click","x":144,"y":48}
{"op":"cancel"}
{"op":"finish","files":{"收件.txt":"已核对","result.txt":"Q170 20"}}
```

音频模式在首次蓝色点击后按计划开始新音频，首块以实际发出时间为准。延迟超过 25 ms 的发包记录标为采集错误。若适配器中途退出，记为 error。超过时限、无法启动、协议错误、无响应、工作结果错误要保留原始日志，不补成通过。操作系统无法启动命令时整次运行中止，该目录不可配对。模型返回失败时不把失败耗时计入成功轮延迟。

## 怎么复核 A 与 B

为 B 重新生成同样种子的计划，换配置名和适配器。原始 run.json 保存计划、选题、客户端名及裁判版本摘要。另按 [条件清单](run.example.json) 保存本轮真实环境、模型与权限为 conditions.json。裁判自动核对计划和采集方式，网络条件及模型设置仍需执行人员核准。正式比较需在重复批次交替先后顺序。

```sh
python3 -B compare.py "$base/A" "$base/B" > "$base/pair.md"
python3 -B compare.py "$base/A" "$base/B" --json > "$base/pair.json"
```

配对前重新读取计划、逐题事件、最终文件。不同题单、不同裁判版本、缺行、重复、顺序变化或异类通道不能直接配对。报告分别列双方都对、仅一方对和双方都错。JSON 的 B_minus_A 只比较双方均成功的同题差值。命中数正值表示 B 多，时间负值表示 B 快。arena.py 只要选中题有失败便返回 1，仍会输出报告。report.json 保留 65 题完整分母，未选标 missing。pair.md 只列预先选中的题。不能把 check 的结果说成完整 65 轮。

桌面、麦克风和原生 Agent 连接使用[现场协议](protocol.md)另测。此接口没有测到它们的系统开销、跨进程权限或真实屏幕变化，不能将此处的传输延迟与 26 ms 或 Skydive 官方数字排在同一榜单。
