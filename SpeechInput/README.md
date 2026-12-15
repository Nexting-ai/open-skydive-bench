# 连续语音误触发评测

在评测仓库根目录运行 `./SpeechInput/check`。默认读取相邻的 `open-skydive` 仓库。也可用 `OPENSKY_SOURCE` 指向下方版本的本地源码。需要 macOS 26 或更高、Swift 6.2 或更高、本机普通话识别资源和系统声音 Tingting、Meijia。

脚本在临时目录生成合成语音，按实时速度送入产品的音频转换、滤波、本机听写和分句流程。检查打断、文字变化、提交和停止事件。首行输出的临时目录包含生成的样本、源码摘要和逐项结果。测试不会开麦、读取屏幕、调用 Agent 或实际启动浏览器。仓库只包含生成方法和合成样例的文字结果。

| 输入 | 预期 |
| --- | --- |
| 两种声音分别说「打开浏览器」 | 各提交一条能解析为启动浏览器的指令 |
| 带噪声的正常指令、振幅降为 45% 的带噪指令 | 各提交一次 |
| 普通聊天、项目提问、改口 | 保留自然语言，每句提交一次 |
| 聊天和两种启动指令降至原振幅的 5% 到 7% | 不打断、不显示文字、不发送 |
| 低频声、宽带噪声和短促敲击 | 不打断、不显示文字、不发送 |
| 单独说「停止」 | 仅停止一次 |
| 同一次听写中依次播放启动指令、噪声、轻声指令、改口、噪声 | 只收到启动和改口两句 |

**范围**　调整振幅只能模拟音量差。没有声纹识别，靠近麦克风的旁人也可能触发操作，声音太轻的用户可能漏识别。真实房间、多人同时说话和扬声器回声消除需要另测。系统识别资源不同，文字和中间结果次数也可能变化。

## 本轮合成回放

[OpenSkydive 0.7.4 · 98eaa3c](https://github.com/Nexting-ai/open-skydive/tree/98eaa3cbdce3c7167a2c5f021bfbc4889a881a6f) 上 13 项通过。

```text
PASS ambient question onsets 1 changes 10 sent ["今天中午我们去吃什么"] stops 0
PASS quiet-chat ignore onsets 0 changes 0 sent [] stops 0
PASS other launch onsets 1 changes 5 sent ["打开浏览器"] stops 0
PASS quiet-other ignore onsets 0 changes 0 sent [] stops 0
PASS browser launch onsets 1 changes 6 sent ["打开浏览器。"] stops 0
PASS quiet-browser ignore onsets 0 changes 0 sent [] stops 0
PASS noise ignore onsets 0 changes 0 sent [] stops 0
PASS noisy-command launch onsets 1 changes 5 sent ["打开浏览器"] stops 0
PASS softer-command launch onsets 1 changes 5 sent ["打开浏览器"] stops 0
PASS question question onsets 1 changes 10 sent ["这个项目还有什么问题"] stops 0
PASS correction correction onsets 1 changes 7 sent ["改成打开备忘录"] stops 0
PASS stop stop onsets 0 changes 0 sent [] stops 1
PASS continuous onsets 2 sent ["打开浏览器。", "改成打开备忘录。"] stops 0
```
