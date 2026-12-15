# Development branch progress

Intake: public main b8e761cfc70ac2b0e3ac57d94eefe4cc2b435965; published 0.12.0 at 83e7055; prior CP01 restored from a checksum-verified archive. The previous known installed user version is unverified and was not accessed. Current product version fields stay unchanged until a release gate is met.

| Stage | Implementation added | Automated | GitHub / device status |
| --- | --- | --- | --- |
| 0.13 | Full recognized media text links, deterministic hypotheses, explicit unknown clocks, bounded versioned derived refresh; single-owner analysis and fault replay | Offline synthetic archive, recovery and preview tests | Exact branch CI and native engine behavior tracked separately |
| 0.14 | Fixed hidden/excluded suggestions in nearby discovery; fixed synthetic quality benchmark | Exact literal/time/source/negative/correction/citation regression | True BGE model not tested here |
| 0.15 | Bounded read-only two-day path query and UI entry; anchors and refs stored in view response, clock sync unknown | Cross-midnight, hidden item, unknown clock, no-write IPC and scan bound | New Swift view awaits compiled result and actual input coverage |
| 0.16 | Single-feed historical context from standard JSON, H1/M15/M5/EMA20, later or equal observation timestamps excluded | Strict as-of, late quote revision, gap/conflict and separate feed fixtures | No MT5 adapter, order history stream, UI card or live account permission |
| 0.17 | Standalone guard verifies committed archive links plus independent restore attestation before classifying any candidate; hard disables deletion | Positive and fail-closed synthetic proofs | Not wired to a trusted live sync or restore ledger; no real retention operations |
| 0.18 | Reproducible 7/90/365-day synthetic worker benchmark, compatibility detach retries with ownership recheck | Benchmarks and compatibility fault mocks | Native vault restore, power/sleep, long-running regression and further optimization pending |
| 1.0 | Not started; prerequisites not passed | None | No MCP server, external data feed, ChatGPT or Notion authorization |

Next work: verify the exact GitHub head's Mac jobs, fix real build failures, reproduce the post-rename/DB-commit fault in an isolated harness, then qualify native recognition/idle and the local scope/restore proof providers. Leave user vault, cloud sync and cleanup untouched.
