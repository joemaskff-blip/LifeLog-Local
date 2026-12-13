![LifeLog Local · Mac 本地个人时间线](docs/images/cover.svg)

<p align="center">
  <a href="README.md">English</a> ·
  <a href="#试用离线日报"><strong>试用离线日报</strong></a> ·
  <a href="#在-mac-上构建">安装说明</a> ·
  <a href="FORMAT.md">文件格式</a> ·
  <a href="CONTRIBUTING.md">参与开发</a>
</p>

**LifeLog Local** 把 Mac 上的应用切换、随手写下的想法和从 iPhone 保存的内容，按时间排在一起。从 Mac 菜单栏就能打开时间线，日常记录和搜索都在本机完成，无需账号、服务器或 GPT。

![浅色模式下的 Mac 时间线，左边显示跨设备去重后的时长，右边按时间列出随记和应用事件](docs/images/timeline.png)

*图中为 SwiftUI 界面和 18 条模拟记录。时间按 UTC+8 显示。[0.4.0 源码预览版](VERSION) · [macOS 13 及以上](#在-mac-上构建) · [构建与测试](https://github.com/joemaskff-blip/LifeLog-Local/actions/workflows/checks.yml) · [MIT 许可](LICENSE)*

## 找回上午看过的文章

上午在手机上收藏了一篇文章，下午在 Mac 上随手记了一句话。晚上只记得「阅读」两个字。搜索一次，就能一起找到那条收藏、相关随记和两条应用开关记录。左侧保留全天统计，方便对照时间。

![深色模式中搜索「阅读」，显示四条跨设备结果，包括一条带有示例网址的收藏](docs/images/search.png)

| 想做什么 | 怎么用 |
| --- | --- |
| 回看一天的时间 | 按需开启 Mac 前台应用记录。设备间重叠的时间只算一次，缺少配对的事件单独列出。 |
| 决定哪些内容入库 | 指定 iPhone 收件文件夹，先核对分享、图片、语音和通知。想搜图中文字时，再对单张图片运行本机识别。 |
| 把记录带走 | 导出含原件的整日记录，提供离线网页、Markdown 和 JSONL。也可以创建加密备份，在新目录验证恢复。 |

## 试用离线日报

**[下载源码 ZIP](https://github.com/joemaskff-blip/LifeLog-Local/archive/refs/heads/main.zip)**，解压后双击 `docs/demo.html` 即可试用，无需安装应用。

1. 在搜索框输入 `五分钟 位置`，找到 15:10 的那条随记。
2. 清空搜索，查看全部 18 条记录。切换到「收藏」，就能看到上午保存的示例网址。
3. 看看为什么有 1 条「配对待核」。18:24 打开了地图，之后缺少关闭记录，所以这段时间没有计入前台时长。

<details>
<summary>用 Python 3.9 或更新版本重新生成模拟日报</summary>

在工程根目录运行以下命令，示例只会写入新建的临时目录。

```sh
DEMO="$(python3 -B Tests/make_demo.py)"
open "$DEMO/Timeline.html"
```

</details>

## 在 Mac 上构建

需要 macOS 13 或更新版本、Apple 命令行工具、Swift 5.9 以上编译器，以及带 SQLite 的系统 Python 3.9 或更新版本。手机事件需要自行配置生成对应文件的快捷指令。核对源码后，在工程目录运行以下命令。

```sh
zsh Start.command --build-only
open build/LifeLog.app
```

脚本执行测试、编译、本机临时签名和隔离自检，第二行启动应用。该版本没有开发者公证，请保留系统安全设置。只检查环境可执行 `zsh Start.command --diagnose`。

## 初次启动与旧版升级

首次启动设置至少 12 个字符的口令，遗失无法找回。Mac 应用在 `~/Library/Application Support/LifeLog Local Vault/` 下创建 AES-256 加密的 APFS 稀疏磁盘映像，容量上限为 32 GiB，磁盘占用随实际写入增长。

**从 0.2.0 升级会新建空库。** 旧版明文目录 `~/Library/Application Support/LifeLog Local/` 保留原样，不会自动导入或加密。请先独立备份旧库。

1. 先用模拟数据，选择专用收件文件夹。程序只读取顶层文件，保留原件。新图片、语音、分享和通知默认先审查。敏感词规则可能漏判，避免接入整个云盘或相册。
2. 按需开启前台应用记录和本机图片识别。排除名单只控制 Mac 记录。前台时长按配对区间估算，图片时间可能来自文件修改时间。语音转写引擎尚未启用。交易记录仅支持[命令行离线导入规范 CSV](FORMAT.md)。
3. 可暂停采集、隔离异常批次并重试。用「巡检原件」检查副本，下载好对应源文件后用「重查原件」尝试修复。媒体校验不保证完整解码，强制退出可能丢失尚未写入的事件。
4. 用「创建加密备份」生成备份，另存到安全介质。只恢复自己信任的备份，恢复到新目录后请检查内容。

## 隐私与限制

退出时请从菜单栏选「退出并锁定 LifeLog Local」，确认加密卷已推出。关闭窗口、休眠或强制退出都可能让资料库继续处于解锁状态。收件原件、文件夹路径等偏好设置，以及复制到卷外的文件不受该卷保护。云盘仍可能同步原件。日报导出包含所选整日的记录和附件，搜索不会缩小导出范围。

命令行示例使用独立的明文目录，扫描时可加 `--review-media` 开启额外审查。不要用真实资料库运行示例。设备同步、权限、休眠唤醒和长期资源占用需要实机验证。

[MIT 许可证](LICENSE)
