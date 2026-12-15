# LifeLog Local 0.40.0 · Build 40002

[English](CP40-R1-PREVIEW.md) · [项目首页](../README.zh-CN.md) · [候选版源码](https://github.com/joemaskff-blip/LifeLog-Local/commit/e07b9bc7bc3b8afb41c44447004013fc5529797f)

**开发预览 · Apple 芯片 · macOS 26 及以上 · 简体中文界面**

LifeLog 是一个本地优先的个人记录工具。它把你选择采集的活动和资料整理到 Mac 的加密资料库里，让你能找回当时的记录，也能点开回答背后的原文。公开发布版仍是 [0.12.0](https://github.com/joemaskff-blip/LifeLog-Local/releases/tag/v0.12.0)。Build 40002 是单独的候选版，使用临时签名，未经 Apple 公证。

## 问过去的事，点引用回到原文

候选版可以把本机回答和支持它的随记或其他记录关联起来。截图展示了当日已观测活动和一条带引用的随记，来自 macOS 原生候选版，内容为合成资料。

![LifeLog 原生对话窗口：已观测活动 32 分钟，回答引用了一条合成随记，可展开查看 3 项依据](images/cp40-r1-conversation.png)

## 看清有记录的时间，也看清缺口

紧凑报告会区分已观测时长、覆盖天数和未知时段。没采集到的时间不按零算，前台时长也不代表专注。截图为原生界面，使用合成资料。

![LifeLog 深色原生周期报告：分别显示已观测前台时长、覆盖 6 天和未覆盖 1 天](images/cp40-r1-report.png)

## 验证范围

- [Build 40002 CI](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49577919229) 通过 Linux、macOS 15 兼容线及 macOS 26 Apple Silicon 原生测试；原生流程验证了隔离加密库、应用签名完整性和 DMG 实际挂载。macOS 15 的兼容线测试不代表该候选版支持安装到 macOS 15。
- 同一批 32 篇合成长材料中，固定 Qwen 1.7B 的标注要点保留率从 32/224（14.29%）升到 **64/224（28.57%）**，没有达到 85% 目标。这测的是原文证据要点保留，不是总体理解或总结准确率。
- 新的 36 条复杂中文查询，前 5 条结果的精确率是 **40.85%**；10 条无答案问题中仍有 4 条误召回。重要回答请点回原文核对。
- 本轮未验证个人资料库迁移、Mac 长时间资源占用和真实 MT5 采集。外部访问默认关闭，不启用自动删除。

上面的截图是候选版预览，不是当前公开的 0.12.0 下载包。
