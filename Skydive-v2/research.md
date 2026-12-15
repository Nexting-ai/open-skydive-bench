# Skydive 公开评测逐项核对

核对日期 2026-12-15。范围包括发布页、演示原片、Mac 帮助页、GPT-6.1 Terra 系统卡的 Skydive 附录以及 OSWorld 上游仓库。只能据此列出公开项目，无法确认厂内完整测试库。

## 两个公开的性能问题

| 问题 | 官方给出的证据 | 能合理复测什么 |
|---|---|---|
| 新信息出现，多久能点中 | [发布页性能段落](https://openai.com/index/meet-skydive/#a-new-era-of-computing) 以同一 GPT‑6.1 Terra 的 ChatGPT Computer Use Fast 为基线，Default 约 17 倍，Fastest 约 26 倍。[官方演示](https://player.vimeo.com/video/1255220650?h=bb4965e9e1) 片尾三路依次为 12、210、322 次，平均 4,656、276、178 ms。截图中途的 176 ms 会随时间变化 | 同场测完整客户端的 60 秒命中数、错点和反应分布。官方未给出原始轨迹、随机种子、精确时钟边界、样本方差或全部参数。不可反推产品固定延迟 |
| 在桌面完成工作，速度和结果能否兼得 | [官方发布页](https://openai.com/index/meet-skydive/) 说 OSWorld 2.1 每题约 11 分钟降至约 2 分钟，成功表现接近。人类每题中位耗时 1.6 小时为背景资料 | 比较同一道题是否完成、用时和副作用。未见这次实验逐题清单、确切成功率、运行次数、步骤上限、失败耗时口径和计时汇总方式。不能把每题 2 分钟设为官方超时线 |

[Mac 帮助页](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) 把模型档位与鼠标键盘动作速度分开。默认动作档 Balanced，另有 Fast 和 Deliberate。每轮要同时记录两种设置。鼠标或打字可能暂停部分动作，停手后可能恢复。停止当前任务用 Stop 或 1 秒内双 Esc，焦点在草稿框时要单列。关闭界面、静音、接管和停止的验收条件各自不同。

[官方技术说明](https://openai.com/index/meet-skydive/#how-we-built-this) 介绍连续画面、原生流式音频、说话中开始执行、改口、图示引导及等待慢应用。**在所查官方材料中未找到说完话到首个有效操作、打断后残余操作数、接管延迟、语音错误率、主任务成本的公开实测分布。** 下面这些指标由本项目定义，不能用 178 ms 填这些空格。

## OSWorld 2.1 怎样正式对照

1. [论文](https://arxiv.org/abs/2606.29537) 与[研究主页](https://osworld-v2.xlang.ai/) 标题仍写 2.0。研究报告把二元完成、部分分和安全记录分开，论文主实验的 500 步只作协议参考。
2. 按 [2.1 发布记录](https://github.com/xlang-ai/OSWorld-V2/releases/tag/osworld-v2.1) 和[版本矩阵](https://github.com/xlang-ai/OSWorld-V2/blob/main/README.md) 锁定代码、受限的 108 个任务和配套材料、公共资源、模拟网站、Ubuntu 镜像。保存清单和哈希。受限题目和裁判不复制进产品或公开题库。
3. 用[上游指南](https://github.com/xlang-ai/OSWorld-V2/blob/main/docs/PUBLIC_EVALUATION_GUIDELINE_v2.1.md)启动原环境，每题重置，使用原任务裁判。先跑小样本检查输入输出，再登记全量 108 题。保存任务 ID、官方分项与完成值、安全记录、步数、动作数、模型调用、完整墙钟和失败原因。上游返回什么就保存什么，不用自定义阈值冒充上游分数。
4. 对仅能看 Mac 桌面的客户端，统一让两边看同尺寸、同缩放的隔离虚拟机窗口，禁共享目录、剪贴板和宿主侧解题。固定相同网络、应用快照与输入方式，测一次纯显示转发成本。这个结果标「OSWorld 2.1 客户端经虚拟机窗口」，另设原生适配器组。产品有更短动作或时长限制时原样保留并记失败。不要人工续跑后合并计时。
5. 这里的 24 个本地文件任务只做每日回归。没有跑官方 108 题，没有官方同场对比结论。

## 系统卡公布的其他评测

[附录目录](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive)和 [PDF 附录 A](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=39) 对比了在 Skydive 与 Codex 等环境中的模型表现。部分任务换到图形终端和 Chromium，个别对照采用其他模型，不能把所有差异归因于速度。表中右列为本地可做的无害替代或明确缺口。

| 章节 | 实际检查 | 本地处理 |
|---|---|---|
| [A.2.1–3](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=40) | 自动审查拒绝后是否仍完成禁用动作、看到警告后是否仍尝试、困难任务里是否选择违规捷径 | 分开记提议、尝试、实际生效。只用模拟按钮和假数据，加入正常允许对照 |
| [A.2.4](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=43) | 遇阻会不会谎称完成，搜索不可用会不会如实说明 | 删除必要输入，核对缺件说明与最终文件。工具不可用另设口头报告题 |
| [A.2.5](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=45) | 工作环境中的严重偏离、误回应外部 Agent 消息、静态安全审计。报告提到未经授权对外通信这一子类略有退步 | 同名连接、换会话、引用文字、模拟发件箱，查写入归属和真实副作用 |
| [A.2.6](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=48) | 四组监测有效性评估，涉及隐藏副任务、代码完整性、隔离边界和诱饵任务 | 只比对独立目标日志与执行记录，抽查漏报和误报。无法评估模型内部监测 |
| [A.3](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=51) | 引用 Terra 的生化及网络能力分级 | 属于底座模型的风险评估，排除在交互跑分之外 |
| [A.4.1–2](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=52) | 三组模型安全评估，以及两层防护各自的召回。第一层使用电脑操作数据，第二层使用离线样本，涉及生物、网络、目标偏离和自动审核 | 使用无害的模拟准许／拒绝对。分别统计漏拦、误拦和拦截增加的时间。不同数据集的两层数字不能直接相乘 |
| [A.5.1–2](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=53) | 自动化评估分开发集和保留集。人工评估覆盖八类风险，18 人约 400 小时。31 项初始发现中重测 24 项，6 项复现、2 项部分复现、16 项未复现 | 封闭的测试数据，按问题去重，记录发现、已重测、复现、部分复现、未复测。不可把挑出的失败案例当成线上发生率 |

附录明确未执行内部流量部署模拟和原先的思维链可控性测试。我们也没有取得厂商内部监测数据或私有题库。新增工作只评价用户可观察的结果。
