# 在后台测浏览器收到方向键的时间

[driver.cjs](driver.cjs) 使用 Playwright 在新建的无界面 Chromium 中访问 [play2048.co](https://play2048.co/)。它不会附加到已打开的 Chrome 或读取用户浏览记录，也不会调用 macOS 的键盘和鼠标接口。每个进程只接受一次 `start`，不保留浏览器配置。测试前先通过页面上的关闭按钮收起新手提示，检查得分为零且棋盘上只有两个 2 或 4。初始布局由网站随机生成。

## 单独验证驱动

需要 Node.js、`playwright-core` 和 Chromium headless shell。若已安装，用 `NODE_PATH` 指向包含 `playwright-core` 的 `node_modules`。若没有与 Playwright 匹配的默认浏览器，可用 `OPEN_SKYDIVE_HEADLESS_SHELL` 指定本机已安装的 headless shell 可执行文件。复测环境使用 Playwright Core 1.58.2 和 Chromium Headless Shell 156.0.8078.4。

在评测仓库根目录执行。第一行只运行本地单元测试，第二行会访问网站并发送三个方向键。两条命令都不需要 Agent 账号。

```sh
node --test Product/browser-2048/test_driver.cjs
RUN_2048_BROWSER_SMOKE=1 node --test Product/browser-2048/test_driver.cjs
```

## 调用协议

运行 `node Product/browser-2048/driver.cjs`，标准输入、输出均为每行一个 JSON 对象。调用方等待上一条响应后再发下一条命令。任意失败会返回 `ok:false` 并关闭浏览器，禁止盲目重发上一次按键。网站载入时间单独记录，首次访问可能超时。测试窗口固定为 860 × 940 CSS 像素。

| 命令 | 返回内容 |
|---|---|
| `{"op":"start","fast":true}` | `url`、`browser`、`fast`、初始 `board` 和 `score`。省略 fast 时逐步等待动画结束。 |
| `{"op":"frame"}` | 经过稳定检查的 `board`、`score` 和原始 Base64 编码的 `jpeg`。 |
| `{"op":"frame","visualOnly":true}` | 长局观察模式。返回 `score`、`jpeg`、`boardRGB`、`boardHash` 与 `board`。有方块颜色无法辨认时仅将 `board` 记为 `null`。 |
| `{"op":"key","key":"left","jpeg":true}` | 发送一次方向键，只允许 left、right、up、down。返回时延、键名、得分及可选的当前页面截图。 |
| `{"op":"close"}` | 结束。输入流关闭时也会关掉这个隔离浏览器。 |

截图只截取测试页面中含有棋盘和分数的区域。请勿把图片写入公开结果。棋盘仅供评测方核对，四行四列按屏幕从上到下、从左到右排列，0 代表空白。观察器读取页面显示的分数和画布像素，不读取游戏的内部对象、存档或随机种子。默认模式支持当前版本的 576 × 576 画布及空白、2 至 64 的短程任务。未知颜色或版式导致检查失败时保留该轮失败，不能当作没有移动。

## 长局画面核验

一分钟测试用 `fast:true` 开局，在需要稳定棋盘时调用 `frame` 并指定 `visualOnly:true`。初始两块检查仍按原规则执行。发键至少 245 毫秒后，驱动取间隔至少 32 毫秒的两份观察，要求分数和从画布坐标 (40, 48) 开始的 480 × 480 区域像素相同。页面不可见、棋盘被遮住、分数缺失或像素持续变化都会中止。驱动不尝试猜测 128 及以上的颜色值。遇到未知颜色时，Agent 仍可根据原始截图决定下一步。

`boardRGB` 为棋盘 16 格从上到下、从左到右的 RGB 三元组。各格采样点的横坐标是 70 加列号乘 120，纵坐标是 80 加行号乘 120，行列从零起算。`boardHash` 是这 48 个字节的 SHA-256 小写十六进制摘要。仅凭采样点或得分变化无法确定每次按键是否有效，`board:null` 时也不能套用六步测试的有效移动推算。

```python
import hashlib
assert hashlib.sha256(bytes(c for rgb in frame["boardRGB"] for c in rgb)).hexdigest() == frame["boardHash"]
```

## 时间和判分

浏览器内的计时通过同一页面的 `performance.now()` 获得，相邻按键间隔应在同一个进程中计算。不要将该时钟的绝对数值与系统时钟或模型时钟直接相减。

- `browser_key_ms` 为被动监听器实际收到对应的可信、非重复 keydown 事件的时间。没有观察到匹配事件时使该轮失败。这里的可信是浏览器事件属性，键由 Playwright 发送。
- `browser_effect_ms` 为事件后首次检测到棋盘图像变化的时间。监听器把画布中心 480 × 480 区域缩至 96 × 96，逐动画帧采样。至少 10 个像素的 RGB 绝对差之和各自超过 30 才计入。未在约 95 毫秒的观察期检测到变化时返回 null。这个时间反映画布内容变化，无法测量真实显示器显示的时刻。
- `dispatch_ms` 和 `effect_ms` 相对在页面布置监听器的时间。Node 端 `elapsed_ms` 包含收到 key 命令后在驱动内的检查、观察和可选截图耗时。
- 快速模式的 `changed` 只表示采样期间有画面变化。上一键的动画可能仍在播放，因此不能据此声称当前键一定改变了棋盘。单步截图也可能仍在动画中。比较一组操作前后的 `frame` 棋盘和得分，另列按键数量、时间间隔和游戏进展。
- 默认逐步模式另外返回 `before`、`after`。每步发送后至少等待 245 毫秒，再取相隔至少 32 毫秒的两份匹配棋盘与分数。此模式的 `changed` 比较稳定棋盘。未改变棋盘的按键不计为命中。

独立驱动测试只验证浏览器和计时。语音理解、会话启动、模型决策和执行器的耗时须由外层运行器测量。
