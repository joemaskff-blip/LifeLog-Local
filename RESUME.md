# LifeLog 0.13.0 云端验收检查点

- GitHub 基线：[b8e761cfc70ac2b0e3ac57d94eefe4cc2b435965](https://github.com/joemaskff-blip/LifeLog-Local/commit/b8e761cfc70ac2b0e3ac57d94eefe4cc2b435965)。
- 本检查点是合成验收源码，不是安装包或发行版。保留 0.12.0 的版本字段和最低系统要求，不要用它覆盖当前安装。
- 先校验 `shasum -a 256 -c SHA256SUMS`。云端运行 `bash Tools/check_local_acceptance.sh`。Linux 支持独立网络命名空间时，可运行 `unshare -Urn bash Tools/check_local_acceptance.sh` 断网重验。脚本只复制项目源文件到临时目录，并用隔离 HOME。
- 如要继续验 macOS，在被明确授权的 Apple Silicon / macOS 26+ 隔离测试环境构建。不要启动会打开真实库的界面，不要连接 iCloud，预装测试引擎后断网核对系统 OCR、中文语音、真实空闲调度、代码签名、隔离加密备份恢复和资源占用。
- 清理预览没有删除、移动、覆盖或提交到 iCloud 的路径。达到估算条件不意味着可以删除。下一轮不得在未经另外授权时增加删除动作。
- 精确验证、失败复现与遗留项见 `docs/validation/0.13.0-cloud.md`，机器可读状态见 `progress.json`。
