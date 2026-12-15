# LifeLog Local 0.35.0 · development

Apple Silicon · macOS 26+ · Apple Command Line Tools · Simplified Chinese UI

From the repository root, run `bash Mac/Start.command --build-only`. This is a development checkout, not an installer. For explicit development launches only, use `bash Mac/Start.command --run-development` in an isolated developer context. The build runs a synthetic smoke test including Apple Vision. Use a normal graphical macOS session. The app is locally signed. Keep an encrypted backup before switching versions. Quit and lock the previous app first. If the existing vault unexpectedly appears as new, cancel.

## 用户安装

请用候选 DMG 把 LifeLog 拖进「应用程序」并替换。备用 ZIP 解压后也拖进同一位置。用户安装不用任何终端命令。见[标准安装、验收和回滚](../docs/dev/CP35-R2-INSTALL-ACCEPTANCE.md)。

## 开发及可选模型工具

从仓库根目录执行以下命令。模型安装需要联网，日常推理在本机进行。已有匹配模型时可跳过安装。

    bash Mac/install-bge.command
    bash Mac/install-qwen.command
    bash Mac/Start.command --build-only

- 「AI 对话」先检索再逐条核验 Qwen 摘录，支持时间、来源、主题和编号追问。点来源卡片回查原文。无可靠摘要时显示检索摘录或资料不足。
- 「记忆与洞察」提供自动归类、纠正、隐藏、排除与日周月档案。恢复会回到原始内容。旧对话和原始记录保留。
- 「语义搜索」支持 BGE、关键词、日期范围和已有 Vision 图片标签。系统标签可能不准确。计划状态需人工确认。
- 「处理中心」设置空闲任务。Dia 只给可信文章域名授权，私密浏览前暂停采集。过滤无法覆盖所有敏感信息。清理仅预览。
- iPhone 快捷指令可用 `/usr/bin/python3 -B Mac/generate.py` 生成未签名模板，需在本机签名后导入。不要提交签名文件、真实收件目录或用户备份。

## Developer handoff

The source of truth for the current candidate is Mac/Source/Sources (SwiftUI), Mac/WorkerSource (offline Python, HTML and Dia script), Info.plist and Assets. Edit those files, then run Start.command to refresh the disposable app bundle. Root Core, Sources and Tests support the 0.5 compatibility build. On main, Source checks runs the compatibility build on macOS 15 and the current Mac app on macOS 26. The latter checks the bundle version, Swift smoke tests, disposable encrypted vault and a subset of Python regressions without downloading model weights. Run the model-dependent tests locally with both models installed.

With the local models installed, run from Mac after building:

    /usr/bin/python3 -B -m unittest discover
    /usr/bin/python3 -B model_test.py
    /usr/bin/python3 -IB idle_test.py
    /usr/bin/python3 -B bench120.py
    LifeLog.app/Contents/MacOS/LifeLog --vault-smoke-test
    LifeLog.app/Contents/MacOS/LifeLog --render-samples

memory.py handles BGE and hybrid retrieval. atlas.py owns memory cards, review state, reports and chat. analysis.py runs offline Qwen. The vault schema stays at user_version 3 with additive ll_* tables. Earlier versions do not apply the new exclusion rules. Keep raw evidence immutable. Exercise recovery on disposable vaults only. Never upload personal fixtures.

Next checks include live Dia permissions, iPhone imports, idle scheduling over multiple weeks and long-history retrieval performance. Vision labels are not full image embeddings. Summaries are extractive. Interest and task labels are heuristic. Model weights are not bundled. Check the upstream terms for BGE-small-zh-v1.5, ONNX Runtime, Qwen3 and llama.cpp.
