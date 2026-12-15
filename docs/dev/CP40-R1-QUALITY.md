# LifeLog 0.40.0 Build 40002 · CP40-R1 质量专项

基线使用 `0e959aa34feb58f97c80dff31ae98533259b3ea4`。原有安装路径、单实例写锁、加密资料库、备份、内置 Python 和临时签名规则保持；不合并 main、不发布、不默认启第二模型。此文记录已知范围，真机验收另行。正式候选以同 SHA 的 Actions、包内证据与模型/性能验收报告为准。

## 已定位的旧模型错误

使用已校验的 Linux CPU 权重与运行时，只重放原封存集中的问题，不把它当另一份独立留出。原始 1.7B 195/207，总长材料 4/16；4B 185/207、长材料 8/16。重放 14 例：输入窗看得到标注句，但模型可输出合法的错误选段或空结果；4B原次一条超时，再次给出合法JSON，但仍未选出目标信息。未观察到这一组由输出裁剪、超8段或校验误拒导致。旧 80 份不修改；独立 32 份×7 要点的长资料集保留原文位置，不接触私人资料。原文引句正确、选择覆盖、自然语言推断正确必须分别报告。

## 统计与检索

- 五年暖缓存按当前资料库增量维护，迟到、修订、隐藏和排除会在同一事务使相应日期的旧汇总失效。未建、断档及预算外仍为未知；不把录屏缺口当零，也不把应用前台当注意力。缓存损坏则回原始路径，不动资料。热缓存不替代原件下钻。
- 隔离 Linux 的百万条统一合成资料，首轮最终压缩实现：五年仪表盘 11.160s → 0.378s，内存 86.03 MiB → 23.45 MiB，有证据日期 583 → 1,826，仍有采集缺口。报告 10.261s → 0.284s。回填131批总20.49s，新增8.17 MiB。数值不代表真机或五年真实运行，冷查/部分筛选/完整证据仍走有界路径；最终合入附加完整性检查后用验收文件的同口径复测更新数据。
- 原BGE真实512题：Precision@5 80.38% → 87.59%，Recall@5 为96.21%；原复杂36题精度63.27%、召回100%，没有提升。另封存36题精度40.28% → 40.85%，召回96.67%；10个负例中仍有4个被误匹配。复杂中文总体没有达85%，不能凭旧集合过线宣称达标。

## 真机验收只三组

1. 完整备份后退出旧版，按标准 DMG 覆盖，核对实际路径、版本、旧资料与锁定状态；未获 Developer ID、公证仍标候选，不要求关闭 Gatekeeper。
2. 在隔离资料测试一份长语音、一份跨日记录、同类词检索；分清观点、条件、未知、引用和确定数字，隐藏/改正后旧材料不再被访问。
3. 在空闲和工作状态切换、锁库、睡眠/唤醒下观察模型队列、暂停/取消、短批校验和五年冷→热；用户实际 16GB Mac 的吞吐与峰值仍需测。不得在真实资料库做破坏性备份恢复。

## 生产合成路径实测及边界

已用固定模型在 Linux 的隔离合成 vault 里完整疏通一组「自动理解 → 原文证据记忆 → 当日报告与索引 → atlas 正式问答入口 → 隐藏后撤回」。同一对材料含「调整」「理由」两个关系，首次因判重降级；将判重限定为同关系后复测，Qwen1.7B 实际调用两次选段、一次关系选择，确定性程序显示准确引句和数量。真 BGE 实际索引／检索四条（其中两条为独立选段）。这是有界关系选择、一个合成样例；不把模型的话当事实、自由生成或普遍答案可靠性。Linux挂载和租约用适配，真机的 Apple 文件系统、安全压力与运行时需实测。

新缓存按真实文件身份与 stamp 验证，进程内有限 TTL 内同次短批仅复用完整性校验，仍按页开模型子进程；不是常驻第二模型，不宣传已省掉模型权重载入。源码重核、压力、锁库、取消、单页预算和失败回退保留。

## 公平小开发对照（不同于封存集）

同一两份合成长资料的14个事先标注证据、另加一个无答案。Linux 固定 Qwen 1.7B 旧 v3 4/14、5次约98.6s；分段不回看 2/14、7次约118.1s；完整性补查 7/14、13次约159.6s，逐字引用19/19，无答案仍0/1。小样本、固定预算，分段本身反而下降，补查改善但仍只有50%，绝非达85%。保留三组真实原始输出的模型验收文件由独立测试提供；这不是封存32份的结果，不能以此替代完整验收。新版按 Mac CI 任务分别保存真实兼容和便携日志，若 runner 取消或没有文件不记为通过。

同一已验证1.28GB权重的暖缓存逻辑 SHA 计量，在两页内复用身份验证约3.26s→1.64s，少一次 1.28GB 逻辑读取；操作系统的三次物理读取增量均为0，不能称为减少磁盘物理读取或模型加载。

### Native packaging regression

Build 40002 compiled and passed Swift smoke checks on macOS 26.7.3, but run 49574817518 rejected the bundle before packaging: the strict resource inventory had not registered the three new Worker modules. The fix recognizes exactly those names for the verified running/current bundle, not for older bundles eligible for a move. The synthetic packaging test stages the actual production resources, reproduces the original rejection, and verifies that extra resources and old bundles with these new names are still denied. Native signature, mounting and artifact status must be read from the follow-up run for the exact fixed commit.
