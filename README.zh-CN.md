# LifeLog Local 0.12.0

[English](README.md) · **[下载 Mac 安装包](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-macOS-arm64.zip)** · [发布说明](https://github.com/joemaskff-blip/LifeLog-Local/releases/tag/v0.12.0) · [Agent 交接入口](docs/AGENT-HANDOFF.md)

LifeLog 把 Mac 应用活动、iPhone 随记、录音、截图和保存的文章整理到 Mac 上的加密时间线里。用中文提问，点开回答下方的引用，就能回到当时的记录。

**Apple 芯片 · macOS 26 及以上 · 简体中文界面**

## 开发预览：0.40.0 · Build 40002

上方下载仍为公开发布的 **0.12.0**。0.40.0 候选版展示了能回查原文的本机回答，以及区分已观测时长和采集缺口的周期报告。

![LifeLog 0.40.0 原生本机对话，使用合成资料，回答带有原文引用](docs/images/cp40-r1-conversation.png)

[查看周期报告截图、实际验证范围及已知限制](docs/CP40-R1-PREVIEW.zh-CN.md)。上图为 Apple Silicon 候选版原生实拍，数据为合成资料。

## 从一个项目名找回当时的记录

在「AI 对话」输入「星河项目」，可以找到一条准备做搜索测试的随记，以及一篇介绍离线检索的文章。点击编号卡片查看来源，也可以追问「第一条的原文」。

![浅色模式的 AI 对话页，星河项目的随记与网页正文分别对应两张编号引用卡片](docs/images/assistant-0.12.0.png)

*两张截图均使用合成资料。这个例子中，模型摘要未通过原文核验，页面直接显示本机检索摘录。*

## 看看哪些话题反复出现

「记忆与洞察」按主题列出记录数量、涉及天数和来源。展开「项目 · 星河」，就能对照两天里的随记与网页。归类有误时，可以纠正、隐藏或排除这条记忆，原始记录仍然保留。

![深色模式的记忆与洞察页，按计划、项目和开发主题归类，星河项目有跨两天的两条依据](docs/images/knowledge-0.12.0.png)

| 功能 | 可以做什么 |
| --- | --- |
| 本地对话 | 先检索，再让 Qwen 选摘，并逐条核对原文。支持连续追问、保存、归档和恢复对话。 |
| 语义搜索 | 结合关键词、BGE 语义相似度、日期范围和来源筛选，查找截图识别文字、语音转写和 Apple Vision 画面标签。 |
| 周期回顾 | 对比日、周、月档案，回看反复关注的主题和可能遗漏的计划。前台时长为估算值，计划是否完成需核对原文。 |
| 采集与管理 | 从指定目录导入 iPhone 文件，按需开启 Dia 指定 HTTPS 网站正文采集。查看后台任务和空间占用，清理仅提供预览。 |

## 安装

1. 如未安装 Apple 命令行工具，先运行 `xcode-select --install`。从旧版升级时，请先备份资料库，再退出并锁定旧版。
2. 解压 [Mac 安装包](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-macOS-arm64.zip)，运行 `Install.command`。应用安装在 `~/Applications/LifeLog-0.12.0/`。应用使用本机临时签名，未经 Apple 公证。若系统阻止打开，请按[源码构建说明](Mac/README.md)操作。
3. 需要语义检索和 AI 总结时，在解压目录运行 `install-bge.command` 和 `install-qwen.command`。已安装匹配模型可跳过。首次下载权重需要联网，推理在本机完成。

**隐私提示**　选择 iCloud 收件目录后，文件会按你的设置跨设备同步。敏感页面过滤可能遗漏内容，私密浏览前请暂停 Dia 采集。隐藏记忆会影响后续检索，已有对话和备份仍保留原内容。

## 开发与 Agent 接棒

先读 **[Agent 交接说明](docs/AGENT-HANDOFF.md)**，也可以[单独下载交接文件](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/AGENT-HANDOFF.md)。当前源码位于 [Mac/](Mac/)，从仓库根目录运行 `bash Mac/Start.command --build-only` 即可构建。[开发指南](Mac/README.md)包含 49 项回归和合成资料自检的运行方法。

[完整源码 ZIP](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-Source.zip) · [SHA-256 校验清单](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/SHA256SUMS) · [历史说明与离线演示](docs/history/0.5.zh-CN.md) · [MIT 许可](LICENSE)
