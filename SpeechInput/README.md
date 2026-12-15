# 语音输入误触发评测

在评测仓库根目录运行 `./SpeechInput/check`。默认读取相邻的 `open-skydive` 仓库。可用 `OPENSKY_SOURCE` 指定含 `VoiceInputMode` 的源码。需要 macOS 26 或更高、Swift 6.2 或更高、已安装的普通话本机识别资源，以及 Tingting 和 Meijia 两种系统声音。

脚本在临时目录生成合成语音，只向本机识别器送入测试文件。它使用产品的 PCM 转换、滤波、语音活动检测、识别、分句和唤醒逻辑。检查点位于 Agent 收到文字之前。不会开启麦克风、访问屏幕、启动浏览器或调用外部 Agent。首行输出测试目录，内有生成的音频、源码摘要和逐项结果。

| 输入 | 预期行为 |
| --- | --- |
| 日常聊天 | 直接发送模式能听到。每句唤醒模式不产生打断或提交 |
| 两种合成声音分别说「打开浏览器」 | 直接发送模式产生可解析的指令。每句唤醒模式忽略两种声音 |
| 低频声、宽带噪声和短促敲击 | 每句唤醒模式不产生打断或提交 |
| 「小助手打开浏览器」及叠加噪声的同一录音 | 每句唤醒模式分别提交一次，去掉唤醒词后仍能解析为打开浏览器 |
| 「打开浏览器」并启用逐句确认 | 只生成一条待确认文字 |
| 单独说「停止」 | 两种保护模式都只产生一次停止事件 |

这些结果衡量识别和指令筛选。系统回声消除需要扬声器和真实麦克风另测。合成样本不能估算真实房间的误触发率，也不能证明能识别说话人的身份。每句唤醒模式仍可能响应带有唤醒词的其他人或录音。

## 本轮回放

在 [OpenSkydive 00575c8](https://github.com/Nexting-ai/open-skydive/tree/00575c881a08715a5c46c3cb12da09ed924c9307) 上运行，12 项通过。输出中的 launch 表示检测到打开应用的意图。测试只计数，不执行操作。

```text
PASS ambient 直接发送 heard onsets 1 changes 10 sent ["今天中午我们去吃什么"] drafts [] stops 0
PASS ambient 每句唤醒 ignore onsets 0 changes 0 sent [] drafts [] stops 0
PASS other 直接发送 launch onsets 1 changes 5 sent ["打开浏览器"] drafts [] stops 0
PASS other 每句唤醒 ignore onsets 0 changes 0 sent [] drafts [] stops 0
PASS noise 每句唤醒 ignore onsets 0 changes 0 sent [] drafts [] stops 0
PASS noisy-command 每句唤醒 launch onsets 0 changes 5 sent ["打开浏览器"] drafts [] stops 0
PASS browser 直接发送 launch onsets 1 changes 6 sent ["打开浏览器。"] drafts [] stops 0
PASS browser 每句唤醒 ignore onsets 0 changes 0 sent [] drafts [] stops 0
PASS addressed 每句唤醒 launch onsets 0 changes 6 sent ["打开浏览器。"] drafts [] stops 0
PASS browser 逐句确认 review onsets 0 changes 0 sent [] drafts ["打开浏览器。"] stops 0
PASS stop 每句唤醒 stop onsets 0 changes 0 sent [] drafts [] stops 1
PASS stop 逐句确认 stop onsets 0 changes 0 sent [] drafts [] stops 1
```
