# CP35-R2 · 打包、签名与独立复核

候选版只支持 **Apple Silicon，macOS 26 或更新版本**。安装前验证独立备份，
等后台任务结束、锁库并退出旧版。打开 DMG，把 LifeLog 拖到「应用程序」，遇到同名应用选「替换」。
推出映像，从 Finder 的「应用程序」启动，确认实际路径为 `/Applications/LifeLog.app`，
版本与资料符合预期。不要直接在映像内使用，也不要创建按版本号命名的日常安装目录。
ZIP 只作备用，解压后执行同样的替换步骤。系统如阻止启动，请停止，不修改 Gatekeeper 或隔离属性。

## 复核方法

* 仅 macOS 26 受控构建任务执行 `bash ../Tools/package_candidate.sh "$candidate"`（从 Mac 目录）。
  已有 ZIP、BUILD-INFO、SHA256SUMS 和已测试的应用是输入。安装不需要运行任何脚本。
  Python 3.11+ 的隔离环境只加载两个固定 SHA-256 的 MIT 纯 Python 布局工具
  [ds_store](https://pypi.org/project/ds-store/1.3.4/) 和 [mac_alias](https://pypi.org/project/mac-alias/2.2.4/)，
  不打入 App、ZIP、DMG，不进入用户资料库。若来源不可用，构建失败，不回退到未校验的代码。
* `hdiutil` 创建 HFS+ 映像，写入 Finder 图标布局、中文背景及可双击阅读的安装说明，生成只读 UDZO；
  验证镜像并检查截断副本会被拒绝，再实际只读挂载检查应用与 Applications 目标。
  逐个比对 ZIP 解压包、映像内应用与原始已测应用的常规文件名和 SHA-256，拒绝嵌入式链接、
  非法身份、Build 或源码提交不符，以及不能通过严格 codesign 复核的应用。
  文件比较不承诺时间戳、扩展属性或 ACL 一致；替换测试是隔离目录模拟，不是用户会话。
* `SHA256SUMS` 含 DMG 和 ZIP 各自哈希，`INSTALLATION-VERIFICATION.json` 提供包、来源、签名及布局复核字段。
  `Install-Guide.png` 是从实际挂载映像重新读取的 RTF 在 AppKit 中的渲染，**不是 Finder 截图**。
  仅在 GitHub 托管机已有屏幕权限且匹配唯一目标 Finder 窗口时才截取该窗口
  `Install-Finder.png`，不捕获全屏、不请求权限。没有该文件时，实机 Finder 窗口外观、布局、
  桌面会话拖放仍待验收，不用模拟图替代。安装验收不表示真实运行或已获公证。
* Linux 入口：`python3 -IB -m unittest discover -s Tests -p test_candidate_package.py`。
  仅覆盖文件、身份及挂载清单解析；不能代替 macOS 挂载。

## 正式分发前的独立签名流程（尚未启用）

本流程只接受临时签名（`Signature=adhoc`），没有 Developer ID 身份，未提交 Apple 公证。
临时签名与 SHA-256 能检测变更，不能证明发行人身份。此构建路径不能当作自动更新信任根。

正式构建需单独审批的 Apple Developer 账号、Developer ID Application 证书及私钥、
受保护的公证凭据和干净构建环境；不能将凭据、签名材料或模型权重提交仓库。
独立发行任务应先审计权限与 Hardened Runtime，从内到外签署嵌套代码和应用并使用可信时间戳，
用 `codesign --verify --strict --deep` 验证签名和预期团队，先将签名 App 的传输 ZIP
交给 `xcrun notarytool submit --keychain-profile … --wait`，确认 Accepted 并审阅日志，
在 App 上 staple 和 validate 后冻结字节。重新测试该应用后再从同一份应用生成分发 ZIP 和 DMG。
DMG 另行签署、提交公证，装订并核验票据；重新只读挂载检查两包内容、团队、版本、
`spctl --assess --type execute` 及隔离下载后的 Gatekeeper 实测。以最后产物重新计算 SHA-256，
保留公证 ID 与复核记录。ZIP 本身不装订票据。任何环节未满足都不发布正式版。
参考 [Apple 公证指引](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)。

## 干净 macOS 安装不要求命令行工具

候选构建设置 `LIFELOG_BUNDLE_PYTHON=1`，内嵌 [Astral 固定版本 CPython](https://github.com/astral-sh/python-build-standalone/releases/tag/20261211)
3.11.18+20261211（ARM64，摘要 `4b206adc9ae9d1e0cb8047e46321f441a1161f5aa894b9ec4a9aa2a48b7b120b`）。
只在云端构建时下载，无用户端安装或下载 Python 的步骤。包内运行时缺失或损坏即拒绝工作，
不会尝试系统 Python 存根。包内不含 pip、第三方模型权重或工具链。组件许可证原文与
源档案 SHA-256 见 `Mac/RuntimeLicenses/PROVENANCE.json`，随同 CPython 许可证进入应用。
自检在标准系统 PATH、隔离 HOME 下从正式应用、解压的 ZIP、只读挂载的 DMG 分别运行内嵌
解释器，核验 Python 前缀、ARM64、常用模块及 SQLite 写入回读；不是未安装 Xcode 的真机测试。
独立开发构建默认不内嵌 Python，有旧候选运行时则拒绝复用该构建目录。
