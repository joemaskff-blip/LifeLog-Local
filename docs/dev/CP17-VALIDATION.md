# CP17 本地检索与证据验收

基线 03dc143e99de011bbe885dee5912a32c252fe4b0，Linux 云端隔离环境，仅合成数据。未上传权重、修改远程分支、接触真实数据或实测 Mac。

## 独立留出与实际 BGE

固定 1,024 条中文标签，开发 512、全新项目留出 512（50%）。开发与留出各 16 项目，名称、题目、业务主题和记录日期分离，案例类别/模板共享。未用留出集调参数。

|集合|指标|原策略|新策略|
|---|---|---:|---:|
|开发|召回率@5|0.9583|0.9583|
|开发|准确率@5|0.7067|0.7376|
|开发|MRR@5|0.9804|0.9804|
|开发|前五误匹配|210|180|
|开发|无答案题命中|12|0|
|开发|引用对齐|1.0|1.0|
|留出|召回率@5|0.9621|0.9621|
|留出|准确率@5|0.6883|0.7155|
|留出|MRR@5|0.99|0.99|
|留出|前五误匹配|230|202|
|留出|无答案题命中|15|0|
|留出|引用对齐|1.0|1.0|

留出组 6 条真实模型暖索引样本：p50 252.083ms、p95 256.287ms；不是全库或 Mac 性能。
引用对齐指返回的来源 ID 与可回读原文一致，不把相关性误配计为正确。留出仍有 202 个前五误匹配，均不代表真实用户结果。四个附加上下文/恶意文本探针保留项目范围并拒答；已知覆盖不等于泛化。

## 实际 Qwen CPU

已锁定 Qwen3-1.7B Q4_K_M + llama.cpp b13267：3/3 拒答正确；真实推理四次、两次无可用证据时在模型前拒答。引用均来自原句，保留否定、条件及矛盾上下文。峰值子进程 RSS 2450260 KiB。
修复真实模型返回 JSON `answer=资料不足` 时旧版误回落到无关摘录；修复前 2/3、修复后 3/3。已检测记录指令不会进入提示，不保证识别所有混淆手法。长期摘要、全量历史与 native Mac 尚需验收。

## 离线与复查

生产 BGE 进程显式覆盖 ORT_DISABLE_TELEMETRY=1。基准运行在内核套接字禁用环境，验证 IPv4 / IPv6 / Unix 套接字均无法创建，子进程继承；不依赖网络做代理阻断。Mac 原生遥测行为尚未验证。

`python3 -B Mac/cp17_offline_linux.py bench_cp17.py --split held-out --model-dir <核验过的BGE目录>`

`python3 -B Mac/cp17_offline_linux.py bench_cp17_qwen_linux.py --model-dir <核验过的Qwen目录>`

两个工具只接受仓库已锁定的模型文件；Qwen Linux 包校验使用官方 b13267 发布 SHA。41 项涉及检索、聊天、证据、重建与行为路径的 Python 回归通过。

## 文件校验

- cp17-release.patch: `7052e56cd0b05cc0d504d171f930faa8439fead3504926cb218df0c90202481c`
- cp17-heldout-release.json: `f8b3b6c4074c77076ce6ab0d2fab2adb2f2166ceffa89511170ccb445d54dfdd`
- cp17-development-offline.json: `9ff022b36861eb2fbfb7f7b7e456febddcfd34e40690e51be9700305f7bd5aee`
- cp17-qwen-before.json: `645218bcea395f194fbf2f9d801b3152112ecb275a74f1448e9a1e9674d0c721`
- cp17-qwen-offline.json: `4c4bfa0387003a47870a55d297f5faef04315fbe60b87c4c43f55752d18903d9`
- cp17-regression-final.log: `91ed64942be40664efaa56bc0fa32543094dd7b7216d2e3223348679fdc3ba33`
- cp17-policy-final.sha256: `1b0c9ca101bb4185e00bcbe4ab32c5a288b256898bed7eda71a26a52ce3d82fb`
