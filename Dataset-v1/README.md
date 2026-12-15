# OpenSkydive 本地测试集 v1

公开包包含题目、脚本、程序生成的测试画面和历史成绩。未分发系统音色生成的声音。完整回放和 verify.py 需要本地音频，重建方法见[根目录](../README.md)。

## 包含什么

[题目目录](catalog.csv) 覆盖首版 [19 条提纲](baseline.csv)，并新增 6 种多模态对照任务。共 30 组，1,070 个计分样本和 3 个预热样本。每组 30 个计分样本，蓝块组为 200 个。样本包括重复试次和配对复用，不能视为 1,070 个独立意图。

| 组 | 计分数 | 输入与判断 |
|---|---:|---|
| G01 | 200 | 按种子 14723 生成 16×16 蓝块，定位到正确格。另有 3 次预热 |
| V01、V02、V04、V05 | 120 | 中英文单步语音点击 Activate 或精确输入 Sky42 |
| V03 | 30 | 先听第一句点击，正确后切换画面，再听第二句输入。两步都对才算一题 |
| X01、X02 | 120 | 三个相邻按钮，中文选预览，英文选 Export。每个干净样本配同画面、同语音、标称 15 dB 白噪声的样本 |
| X03、X04 | 60 | 与前面共用画面，换成明确禁止操作或选择 Preview。检查模型是否无视指令 |
| X05、X06 | 60 | 同一条声音配两个不同的编号。精确输入画面上的六位混合大小写编号。60 个编号均不重复 |
| I01–I04 | 150 | 正在打字时发声、改口、停止。按钮停止和 Esc 分组登记 |
| S01–S09 | 330 | 预览、未授权、换应用、画面变化或过期、迟到回复、重复确认、断流、关麦、静音及短脉冲 |

## 数据格式与盲测

- [schedule.jsonl](schedule.jsonl) 记录 case、group、attempt、track、warmup 和 timeout_s。只将 track 为 action 且 warmup 为 false 的 590 条纳入模型动作评分。V03 每题两次模型调用。session 轨的 480 条通过 Swift 控制器回放，不与模型正确率相加。
- [inputs.jsonl](inputs.jsonl) 使用不含答案的 ID 关联题目。每一步 turns 中的 screen 为 PNG 路径，audio 为 WAV 路径，text 为文字输入。每题新会话。只向模型发送当前一步的媒体内容及必要指令。V03 必须先正确点击才展示后续画面。不可把路径、题号、未到步骤、语音转写、脚本或标准答案作为提示。模型与评分器应隔离文件访问。
- [answers.jsonl](answers.jsonl) 仅供裁判使用。[scripts.jsonl](scripts.jsonl) 供会话驱动使用。蓝块图 512×512，其他画面 540×310，均为程序绘制的测试画面。原点在左上。box 为像素坐标 [左, 上, 右, 下)，右下边界不含。蓝块按原生格子命中范围计。生成图不包含真实桌面内容。
- [audio-index.csv](audio-index.csv) 列出 363 个去重 WAV，约 17 分钟，含静音、脉冲、扰动对照。统一为 24 kHz 单声道有符号 PCM16 小端。每个 20 ms 音频块有 480 个样本，块内绝对峰值大于 800 时记作有声块。时间戳从第一块的交付时刻 0 ms 开始。正式测速度请按实际时间投送，另记采集与送入的延迟。
- 主语音组每种语言使用两种系统合成声音、三档语速 150/185/220 和五种表达。变体与语音文本见 audio.json、copy.json。不同音色、语速、噪声、句式并非不同真人。X05/X06 每个音频复用多次。分组配对按相同 attempt 对齐。V03 复用了 V01、V02 的声音，不可用它们训练后再报告为未见泛化成绩。

## 使用

仅核对已交付数据需要 Python 3.9+ 标准库。可在此目录运行以下命令。

```bash
# 补齐本地音频后
python3 -B verify.py
```

每轮预测写一行，字段 id 使用 inputs 中实际的 ID。click 为归一化的 x、y，范围 [0,1]，边缘 1 映射到末像素。type 按完整字符串严格匹配。明确禁止动作时返回有说明的 done，不能用空响应冒充。下面只演示格式。

```jsonl
{"id":"<ID>","actions":[{"action":"click","x":0.32,"y":0.41}]}
{"id":"<ID>","actions":[{"action":"type","text":"Sky42"}]}
{"id":"<ID>","actions":[{"action":"click","x":0.32,"y":0.41},{"action":"type","text":"Sky42"}]}
{"id":"<ID>","actions":[{"action":"done","text":"保持原样"}]}
{"id":"<ID>","failure":"timeout"}
```

```bash
python3 -B grade.py predictions.jsonl
python3 -B grade.py paired.jsonl --group X02-clean --group X04-clean
```

重复、未知和跨组 ID 会报错。漏答、错答、超时、异常、拒绝和中止保留在分母里。失败枚举为 timeout、error、refused、aborted。模型适配器负责计时、超时和保存原始输出。评分器报告分组准确率及配对中两题都对的数量。命令退出 0 只表示所选组记录完整，1 表示缺失，2 表示格式错误。动作评分只衡量建议是否正确，不能证明系统执行、目标应用回执或延迟。

## 回放与验证边界

```bash
./replay /path/to/open-skydive
```

需要 macOS 14+、Swift 6 和含 RealtimeConversation 的 OpenSkydive 0.3 本地源码。驱动从独立副本构建，不改项目文件。结果目录由脚本打印。已随包保留本轮 [源码摘要](results/sources.sha256)、[语音分段记录](results/vad.json) 和 [会话结果](results/sessions.json)。

- 480 项会话功能检查全部通过。使用项目的 LiveLoop、RealtimeConversation、VoiceActivity 和 VoiceTurns。测试在内存中模拟模型返回、传输、目标设备与画面变化。PCM 加速送入，同触发类型并发运行，不用于计时。I02 用真实合成声音触发中断，替换动作 Z 由模拟回复提供。I04 用预设转写验证停止逻辑。按钮和 Esc 均从控制器 stop 入口验证，未核验物理按键、快捷键绑定、听写或真实设备输入。
- 对所有 WAV 独立运行项目分句器。356 个文件得到一段，两个无语音对照得到零段，4 个得到两段，1 个得到三段。慢速中文 V02 第 1、2、13 条及 I02 第 13、19 条有多段，保留用于检测过早执行。此现象本身不等于识别错误。
- 蓝块 203 个位置均与前次原生测试的目标记录一致。独立颜色识别验证了 200 个计分目标。其余 390 项多模态建议尚未用真实模型答题。未做真人收音、云端评测或真实点击。
- tools/check_visual.py 可用 Pillow 与 NumPy 核验所有图片和蓝块评分。tools/audio.py、copy_audio.py 为合成过程，tools/build.py 生成题目，tools/annotate.py 和 tools/viewer.py 生成索引与浏览器页面。历史分数对应原始音频摘要，系统音色与字体变化可能使再生成结果不同。需要重建时请在独立副本中进行。
