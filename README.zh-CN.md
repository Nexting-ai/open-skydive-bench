# OpenSkydive Bench

**同一个模型边听边看，能不能更早做出正确决定，听见改口还能改？** 我们从 [Skydive](https://openai.com/index/meet-skydive/) 的连续交互里抽取这个问题。评测只收录模型根据原声和画面亲自选出的动作。

[English](README.md) · [计时与评分方法](Skydive/README.zh-CN.md) · [逐事件报告](Omni/REPORT.zh-CN.md) · [推理内核](https://github.com/Nexting-ai/open-skydive/blob/v0.9.1/research/omni/README.zh-CN.md)

## 改了什么，快在哪里

同一张 H200、同一份 Qwen2.5-Omni-7B 权重、同一段合成普通话和变化的画面。我们改变推理时机，保持输入与执行规则一致。整句组等连续六个安静包后开始推理。流式组在说话时反复更新候选，在第一个安静包就开始最后一次推理。

| 从标注话尾到正确虚拟按键的中位数 | 第二句 | 第三句 | 第四句 | 170 毫秒内命中 |
| --- | ---: | ---: | ---: | ---: |
| 整句原声 | 174.2 ms | 173.1 ms | 162.1 ms | 3/9 |
| 流式原声 | 130.1 ms | 130.5 ms | 119.9 ms | 9/9 |

**逐句配对后，等待时间缩短的中位数是 43.6 毫秒。** 最后一次模型调用的中位数为 43.6 和 41.9 毫秒。主要收益来自把计算移到确认静音的等待期内。流式组在话尾前出现过正确候选 9/9，话尾前实际按键 0/9。整个测试集的累计模型调用耗时约为整句组的 5.68 倍。

- **改口**。两组都成功 3/3。模型可以反复修改候选，旧目标没有被按下。
- **停止**。两组都成功 0/3，每次都多按了一次。计分保留模型的错误。
- **变化画面**。两组在只改变中间帧的题目都答对 6/6，左右位置互换的题目都答对 12/12。

四句音频间隔 800 毫秒，同一段重复三轮。准备时间 20.25 秒单列。每秒采样一张图，输出限数字或停止码。170 毫秒是本项目的语音目标。真实桌面、开放任务和官方 Skydive 同场表现尚未测量。

## 离线核对

用 Python 3.11 以上版本和标准库即可核对已发布的六份原声轨迹。命令不访问桌面、麦克风或模型服务。

```sh
git clone --depth 1 --branch v0.2.1 https://github.com/Nexting-ai/open-skydive-bench.git
cd open-skydive-bench
python3 -B Skydive/report.py
python3 -B Skydive/report.py --json > report.json
python3 -B -m unittest discover -s Skydive
```

复算基于历史记录。要用新音频实际跑模型，参阅[自部署指南](https://github.com/Nexting-ai/open-skydive/blob/v0.9.1/research/omni/DEPLOY.zh-CN.md)。仓库中保留的设备、客户端与安全保护回归记录不参与本报告。

[MIT 许可](LICENSE) · 独立开源项目，与 OpenAI 无隶属关系。
