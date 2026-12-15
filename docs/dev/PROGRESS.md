# CP11–CP15 integration candidate

Reverified baseline: [146ead7](https://github.com/joemaskff-blip/LifeLog-Local/commit/146ead7019b0c246858f10f640899989e94ba6e5) on development/1.0-rc-candidate; all three [baseline jobs](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49487292185) passed and a baseline ad-hoc Mac artifact was emitted. Scope: superseding candidate on development/cp15-core-integration; app version fields unchanged. Code/test results below are cloud-side; no user-device access or account activation.

| Stage | Implemented / executed | Not proven or not released |
| --- | --- | --- |
| CP11 memory | Two-pass project+topic BGE ranking with lexical fallback and cited chunk scores; preserved negation in extractive replies; 160 development + 160 held-out labelled queries with no held-out tuning | 8/48 held-out negatives still return a match; tiny templated cases don't represent all user queries. True Qwen/native Apple not run. Earlier synthetic fixtures cover contradiction, long text, exclusions, date context and multi-turn fallback. |
| CP12 local read | Default-off one-shot private CLI, verified committed archive and vault-session checks, scope to approved dates/categories, hashed/expiring credentials, live revocation, bounded locks/rate, audited counts with no raw records; Mac settings shows instructions only | App does not automatically grant tokens or run a listener. Encrypted live mount/PID and UI require exact native validation. No text-search grant yet. |
| CP13 adapters | Published Secure MCP Tunnel setup contract, no-listener bridge executing the CP12 fixed local process and returning only approved counts; simulated end-to-end grant/query/revoke. Notion append-only typed HTTPS transport and durable idempotency, independent exact-text authorization, revocation review with no auto-deletion | Actual OpenAI tunnel/workspace and Notion OAuth not activated; iPhone native custom registration unsupported per official web-only help; no promise of arbitrary mobile personal memory. Provider/data transfer policy must be accepted before future real payloads. |
| CP14 MT5 | EA source listens for trade observations and closed market bars; persistent local receiver, exact dedupe and gap/clock proof, synthetic path into old lifecycle/as-of reports. Static source contains no order execution methods. | No native MetaEditor compile/terminal test, no true feed/offset/coverage test. Raw protection notices do not alone prove a historical SL/TP sequence. No automated deployment or broker connection. |
| CP15 integration | Source checkpoint, full portable suite, independent authorization/replay/security review, Mac CI artifact recipe extended to CP15 branch. | This branch's exact hosted Mac outcomes and candidate ZIP must be read from GitHub after its commit. Still not installed, notarized, merged or released. |

For reproducible results and source hashes see [TEST-REPORT](TEST-REPORT.md) and the test evidence next to this source checkpoint. For design decisions, limits, and next gates see [SECURITY](CP15-SECURITY.md), [integration](../validation/0.21-external-adapters.md), and [handoff](../AGENT-HANDOFF.md).

## CP16 · macOS temporary-path compatibility

Baseline: `development/cp15-core-integration@03dc143e99de011bbe885dee5912a32c252fe4b0`. On that commit, [Actions 49491986753](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49491986753) passed Linux and the macOS 15 compatibility job; latest Apple Silicon build, signature and disposable encrypted-vault checks passed, but seven test cases shared one temporary-path failure. This prevented candidate packaging.

CP16 stages the disposable lab under its physical path. The live path gate permits only the standard Darwin `/tmp` and `/var` aliases, and only when the resolved and expected physical paths match exactly. Nested and caller-created aliases still fail closed. Vault root identity is rechecked; replacing a vault or control directory using the same name denies reads. A separate flaky path-report test now pins external free-disk telemetry, retaining full output and database equality assertions. Candidate packaging is configured for `development/cp16-20-product-candidate` after tests.
## CP17–CP20 integrated source candidate
CP17 improved evidence filtering and local Qwen refusal/quote handling, with 1,024 Chinese labels and a fixed 50% holdout. CP18 integrated seven explicitly scoped read views, signed bundled local operator controls, separate typed consent and simulated Notion queue. CP19 wired passive intake, private spool checks and a review screen to the unlocked vault. CP20 joined product flows in a new subprocess acceptance test, ran the portable suite, and closed the defensive review issues in the [acceptance matrix](CP20-PRODUCT-ACCEPTANCE.md). macOS, iPhone, real platforms and MetaEditor are intentionally tracked separately.

## CP25 research candidate

CP21–CP25 product candidate uses shared observed statistics, deterministic reports, interactive native overview, scope-bound local analysis packages and voluntary preregistered studies. See [completion matrix](CP25-PRODUCT-ACCEPTANCE.md).

## CP30 Candidate
See [the acceptance and rollback manual](CP30-OPERATOR-ACCEPTANCE.md), [the P0–P3 register](CP30-DEFECTS.md), and [the CP01–CP25 feature evidence matrix](CAPABILITY-MATRIX.json). Candidate build uses 0.30.0 (30001) on Apple Silicon/macOS 26+, not a formal 1.0 publication. Current and macOS 15 compatibility are different builds; verify matching SHA and expected skips before making claims. No personal device/account was used.

## CP31—CP35 intelligence candidate
Source checkpoint follows `922a28c` on `development/cp31-35-intelligence-engine`. [Exact scope and truth boundaries](CP35-INTELLIGENCE-ACCEPTANCE.md): deterministic question planning and cross-device statistics, revocable answers, source-bound lineage, native report/status reading, and opt-in observational research. New local-model measurement and remaining broad research/UI goals are not claimed. Inspect the Actions run for the exact current SHA rather than this prose.

## CP35-R1
Limited follow-up on intelligence branch. See [fix, evidence and remaining matrix](CP35-R1-ACCEPTANCE.md). Stats proof, source JSON and new build intentionally remain separate from general AI claims.

## CP35-R2 · install lifecycle candidate

- 0.35.0 (35004): standard Applications replacement, no versioned user install folders, role-separated source builds, bundled worker runtime, and strict legacy bundle review.
- Real macOS DMG and fallback ZIP are built from the same signed candidate. Run and artifact receipts are the source of truth for results; user-session activation, Dock and Gatekeeper remain separate device checks.
- Candidate only: no auto-update, no formal Release, no automatic deletion and no model or user data in the installer. See [install acceptance](CP35-R2-INSTALL-ACCEPTANCE.md).

## CP36–CP40 · 0.40.0 候选

- CP39 用同一可见区间集清点侧栏、仪表盘和问答，合成两设备复现 2h48 与 3h35 的口径区别。
- CP37/38 接入空闲时后台理解及多来源可回查问答；锁库、撤销、短页和模型缺失必须保持明确状态。
- CP40 用实际 CLI 测试 10 万及百万合成记录，保留有界查询及未知覆盖标记。真实模型报告和精确 CI 结果单独核对后交付，未声称真机通过。
