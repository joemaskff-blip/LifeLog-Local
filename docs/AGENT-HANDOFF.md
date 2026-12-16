**当前候选为 [CP40-R2 · Build 40003](dev/CP40-R2.md)。** 旧版交接记录仅供历史查阅。

# LifeLog Local · Agent handoff / 开发交接

Repository https://github.com/joemaskff-blip/LifeLog-Local
Current handoff: CP36–CP40 local intelligence candidate, based on CP35-R2 installation. Start from the actual candidate commit identified in the build verification and CI, not the old 0.12 release.
[标准安装与回滚验收](dev/CP35-R2-INSTALL-ACCEPTANCE.md) · [0.40.0 候选验收](dev/CP40-CANDIDATE-ACCEPTANCE.md).

## 接棒提示词

请从候选包校验报告标注的精确提交或同一提交的源码包接管，先读 Mac/README.md。新版位于 Mac/，根目录 Core、Sources、Tests 保留 0.5 兼容版。在隔离目录构建与测试。原始数据只读保留，不上传真实记录、截图、录音、密钥、签名快捷指令或备份。使用合成数据复现问题。报告区分已验证、待验证和未实现。

## Reproduce

Verify the three assets with shasum -a 256 -c SHA256SUMS. Use an Apple Silicon Mac running macOS 26+, Apple Command Line Tools and a graphical login. The app is ad hoc signed, not notarized. Start in the extracted source root. Skip model installation if matching models are already installed. Download scripts need network access. Inference runs locally.

    cd Mac
    bash install-bge.command
    bash install-qwen.command
    bash Start.command --build-only
    /usr/bin/python3 -B -m unittest discover
    /usr/bin/python3 -B model_test.py
    /usr/bin/python3 -IB idle_test.py
    /usr/bin/python3 -B bench120.py
    LifeLog.app/Contents/MacOS/LifeLog --vault-smoke-test
    LifeLog.app/Contents/MacOS/LifeLog --render-samples

Check the candidate’s exact CI and current test report rather than reusing historical results. On main, Source checks runs the compatibility build on macOS 15 and the current Mac app on macOS 26. The latter checks the bundle version, Swift smoke tests, disposable encrypted vault and a subset of Python regressions without downloading model weights. Run model-dependent tests separately with both models installed. Fresh-machine model downloads, live Dia permissions, device imports, extended idle runs and long-term power use need independent testing.

## Code map

- Mac/Source/Sources contains SwiftUI. Assistant.swift handles chat, Atlas.swift manages memory, Memory.swift displays citations, Archive.swift coordinates background work, Dia.swift and Article.swift handle opt-in capture.
- Mac/WorkerSource is copied into the app by Mac/Start.command. Edit the source and rebuild. lifelog.py provides IPC and vault operations, memory.py handles BGE and lexical search, atlas.py handles cards, reports and chats, analysis.py and layers.py handle offline inference and daily archives.
- SQLite user_version remains 3. Additive ll_* tables store derived memories, corrections, reports and chats. The vector cache is rebuildable. Older builds do not honor new exclusions. Never migrate a live vault during tests.
- Answers use checked excerpts. Vision tags complement OCR. Topic, person and pending-plan labels are heuristic. Priorities include retrieval quality, multi-turn scope, actual permissions, interruption recovery and reducing whole-library scans. No full image embeddings or guaranteed task completion inference.

## Long-cycle candidate branch

The version and release commit at the top of this document describe the published app, not the development branch head. Resume from the verified head of `development/0.13-local-evidence` or the latest checksummed candidate archive. Start at [PROGRESS](dev/PROGRESS.md), review [known issues](dev/KNOWN-ISSUES.md), reproduce with `bash Tools/check_local_acceptance.sh`, and consult [the native checklist](dev/REAL-DEVICE-ACCEPTANCE.md). Do not ask for private source records or read a live vault.

### CP03–CP10 source candidate
Start with [RESUME](../RESUME.md) and [release audit](dev/RELEASE-AUDIT.md). The earlier CP02 CI is a baseline, not candidate evidence. Do not promote the candidate, expose real data to the fixture gateway, or turn on any cleanup.

### CP15 candidate

The same CP10 basis is 146ead7, with published cloud candidate artifact [16854456597](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49487292185/artifacts/16854456597) (expires 2026-12-22 UTC). For CP15 resume from the exact candidate branch head or validated private source checkpoint. Start at [progress](dev/PROGRESS.md), [tests](dev/TEST-REPORT.md), [security](dev/CP15-SECURITY.md), and [operator setup](validation/0.21-external-adapters.md). Read the delivered result for *this* CI run before announcing a Mac artifact. Right now no real MT5, OpenAI, Notion or user-vault connections have been authorized.

### CP20 integrated source candidate
Start with [CP20 product acceptance](dev/CP20-PRODUCT-ACCEPTANCE.md) and [RESUME](../RESUME.md). Fetch the exact head from `development/cp16-20-product-candidate` and associate the matching Actions run, not the older CP10 artifact or the failed CP15 current-Mac job. Full protection lifecycle, live private accounts, iPhone, MetaEditor, native GUI/resource behavior still need independent acceptance. Retain all original evidence and keep external access/auto-delete off.

## CP25 handoff
Use `development/cp21-25-research-engine` exact GitHub HEAD (baseline db4994c); verify that the matching Actions run and each artifact belong to that SHA. Full portable sources, a binary-safe patch and reproducible evidence are in the candidate source ZIP. Start at `docs/dev/CP25-PRODUCT-ACCEPTANCE.md`, `Tools/check_local_acceptance.sh`, and the CP21–25 validation documents. Native CI renders synthetic screenshot files; it is not user-device acceptance. No formal release, main merge, real-account access, automatic deletion or automatic intervention.

### CP30 independent review
Use `development/cp26-30-final-candidate` and the exact artifact SHA. Read `docs/dev/CAPABILITY-MATRIX.json`, `CP30-DEFECTS.md`, `CP30-OPERATOR-ACCEPTANCE.md`, and all dated model evidence. Re-run `python3 -IB Tools/check_capability_matrix.py` and `bash Tools/check_local_acceptance.sh` from clean source. Confirm local immutable report revisions, dependency-proof stale handling, exact timestamp/currency trading observation only, independent sealed restore and same-day study attestation as self-report, not causal inference. Default no external services or actions. Device-dependent tests remain explicitly separate.

### CP30-R1 bounded candidate
Use the same candidate branch, but verify the exact new head and build **0.30.0 (30002)**. The earlier 30001 artifact is only a baseline. Start with [the focused operator/independent-review checklist](dev/CP30-R1-ACCEPTANCE.md) and the per-SHA evidence JSON inside the candidate artifact. An old failed or passed macOS job must not substitute for the new exact run. Stop after candidate review; do not merge or publish.

### CP31–CP35 intelligence candidate
Use the exact head of `development/cp31-35-intelligence-engine`. Read [the current acceptance and risk matrix](dev/CP35-INTELLIGENCE-ACCEPTANCE.md) and the tested build receipt. The main path is now local deterministic statistics and bounded evidence selection; real new model benchmarks, long-horizon semantic conclusions, and physical upgrade/idle cases are not claimed. Do not copy real data into any lab, merge main, or release 1.0.

### CP35-R1 bounded intelligence candidate
Start at the exact branch head and [the three-chain physical checklist](dev/CP35-R1-ACCEPTANCE.md). Snapshot-scoped chat proof does not revive hidden material. Model spans are optional and read original material; a model omission is not an affirmative fact. Persisted deterministic backlog is intentionally not treated as complete. Review signed exact candidate, not Build 35002. Do not merge or publish.
