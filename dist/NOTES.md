## LifeLog Local 0.12.0

本地 AI 对话与可追溯引用、长期记忆、语义搜索、日周月洞察，以及可选的 Dia 文章采集。问题优先查找原始记录，模型摘要采用可核验的摘录。人物、兴趣与计划为自动归类线索。

### 下载与安装
- **LifeLog-0.12.0-macOS-arm64.zip** 适用于 Apple 芯片、macOS 26 及以上，需要 Apple 命令行工具。先备份并退出锁定旧版，解压后运行 `Install.command`。应用为本地临时签名，未经 Apple 公证。若系统阻止打开，请从源码构建。
- 模型按需用 `install-bge.command`、`install-qwen.command` 下载，推理在本机执行。附件不含权重、个人资料库或签名快捷指令。
- **LifeLog-0.12.0-Source.zip** 为该版本公开源码。**SHA256SUMS** 用于核对附件。

### Agent handoff
Start with **AGENT-HANDOFF.md** in Assets and [Mac/README.md](https://github.com/joemaskff-blip/LifeLog-Local/blob/83e7055dfc977278b8b7518439fc8720945e8479/Mac/README.md). Work in `Mac/` for 0.12.0. The root-level legacy implementation targets 0.5. The public build passed 49 local regression tests, Swift smoke checks and a synthetic Qwen test. Live permissions and long-term performance still need validation.

Verify downloaded assets with `shasum -a 256 -c SHA256SUMS`.