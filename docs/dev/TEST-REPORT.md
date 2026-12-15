# CP15 integrated test report

- Source base [146ead7](https://github.com/joemaskff-blip/LifeLog-Local/commit/146ead7019b0c246858f10f640899989e94ba6e5); clean local candidate tree and SHA-256 manifest. Exact GitHub commit may differ from local identity because the approved GitHub writer creates the commit.
- Cloud Linux without a user app or private data: `unshare -Urn bash Tools/check_local_acceptance.sh` **142 passed, 1 skipped**; `unshare -Urn python3 -IB -m unittest discover -s Tests` **114 passed, 2 skipped**. Optional Qwen and native hdiutil are the skips. Replay, mixed restore and JS preview each passed. Swift CI is separate from CPU Linux.
- CP12 synthetic six local CLI tests cover default deny/full grant/query/revoke, fail-closed integrity, audit, record exclusions, lock and rate. CP13 15 tests include actual local worker subprocess for a synthetic vault, fake-provider Notion responses (including a completed append whose response is lost), typed failure paths, partial data refusal and independent exact-text authorization. No account or public listener exists in the test setup.
- CP14 21 combined offline collector/lifecycle/market tests cover terminal fixture ingestion, content/sequence conflicts, incremental scan, clock evidence, bounds, M5/M15/H1 observation and late revisions, and exact serialized decision view stability. They do not compile MetaEditor code.
- CP11 real BGE pinned assets checked against source hashes, CPU ONNX Runtime 1.32.0, no network in actual execution. 320 labelled queries, 160 dev and 160 held-out, 16 distinct projects per split. Frozen rule `anchor_guard=true; floor=.44; topical_floor=.42`; fixture SHA-256 `ba8282c31f3d23a567e507775db76430eea14f6b8e56c86c08e7261e8bc9cfa4`. Dev tuning never uses held metrics. Both share controlled case templates; this is not generalization to a user corpus.

| Metric | Baseline held-out | Proposed held-out |
| --- | ---: | ---: |
| Recall@5 | 100% | 100% |
| Precision@5 | 27.35% | 94.67% |
| MRR@5 | 1.00 | 1.00 |
| Citation accuracy in returned references | 100% | 100% |
| Wrong results shown | 425 | 9 |
| Negative queries with a hit | 32/48 | 8/48 |
| Cached scorer p95 (local integration rerun) | 3.52 ms | 2.86 ms |

The production-like warm-index rerun used six queries with real CPU model launches: median **293 ms**, p95 **328 ms**, not Mac/native timing and not a throughput guarantee. One case in that small latency sample was an unresolved negative. The guard did not reduce recall on this corpus; larger independent/real conditions are deferred. Qwen was not loaded or run. Statement extraction is tested with model stubs and now retains a full contiguous source sentence around a purported quote instead of clipping a negation.

See archive logs and held-out metrics for details and replay commands. Do not say this candidate passed the previous exact commit's CI or a real user-device test.

## CP16 portability and security regression

Cloud Linux reproduction: run `Tools/check_local_acceptance.sh test200_local_read test192_tunnel` with a disposable symlink as `TMPDIR`. Baseline: 7 errors in 13 cases, all at the strict path gate. After: 15 pass and one Darwin-only case skips among 16 cases. This reproduces alias path semantics, not macOS kernel behavior. The Darwin-only regression runs with the actual system `/tmp` alias in macOS CI. Additional tests deny caller-controlled root and mounted-store aliases, directory replacement, expired/revoked credentials and out-of-scope queries. No live data or external accounts used. Verify Actions on the exact candidate head before reporting a native pass or packaged artifact.

[独立中文模型报告](CP17-VALIDATION.md)

## Integrated CP20 Linux acceptance
Run the exact candidate using `Tools/check_local_acceptance.sh` and `Tests` (root compatibility). Worker expected 172 tests, two environment skips (optional native model test and macOS system alias), compatibility 116 tests with two Apple-only skips; exact executed logs are bundled. Additional isolated checks: 1,000 inbox files / 500 sessions / no duplicates, mixed-day restore with 53 receipts, and Node preview on 18 fixtures, all passed. Separate targeted MT5 protocol/time/replay regressions: 28/28. Synthetic media soak: 2,048 one-pixel items, 128 warm cycles, 2.69 ms p50 / 3.11 ms p95, ~49.3 MiB process peak RSS, 27.6 MiB steady sampled RSS; no duplicate records, extra recognition calls or database growth in the stable cycles. The mock recognition worker is not a production Mac OCR, power, or long-term measurement.

## CP25 research candidate

See [CP25 product acceptance and performance](CP25-PRODUCT-ACCEPTANCE.md), [statistics validation](../validation/0.23-statistics-periodic.md), [external package](../validation/0.24-external-analysis-package.md), [research](../validation/0.25-behavior-research.md). Exact portable logs are in the candidate evidence ZIP. Cloud metadata performance is not Mac/native or media performance.

## CP30 Candidate
See [the acceptance and rollback manual](CP30-OPERATOR-ACCEPTANCE.md), [the P0–P3 register](CP30-DEFECTS.md), and [the CP01–CP25 feature evidence matrix](CAPABILITY-MATRIX.json). Candidate build uses 0.30.0 (30001) on Apple Silicon/macOS 26+, not a formal 1.0 publication. Current and macOS 15 compatibility are different builds; verify matching SHA and expected skips before making claims. No personal device/account was used.

### CP30 supplementary model and load evidence
See [model measurements and limits](CP27-MODELS.md). The five-year synthetic workload has 131,472 items and 262,872 bounded query rows after raising the explicit ceiling to 320,000, with no omitted dates in that fixture; the earlier 240,000 ceiling marked 160 days unknown. Re-run `Tools/bench_cp30_dense.py`; this fixture is augmented metadata, not sustained five-year use. Separate stage verified 64 generated PNGs (5,591,868 bytes) were imported, independently backed up, restored, and still present in the original inbox. The native runner and its screenshots will be reported only after exact candidate CI passes. No physical power/thermal or iPhone claims.

CP30 native integration checkpoint: exact first candidate native job ran and identified a Swift tokenization error around the save-panel enum comparison. Linux passed. This follow-up adds the required whitespace and reruns the full workflow on a new candidate head. Do not infer native success from previous runners.
The second candidate native job compiled further and found the historical report exception handler's local Swift `error` binding shadowing the UI error string. The third snapshot qualifies the UI property. Independently, the second attempt macOS 15 runner compiled and executed all 116 compatibility tests, then failed its encryption smoke check safely. No fail-open downgrade was made.

## CP31—CP35 integrated checks
Run `unshare -Urn bash Tools/check_local_acceptance.sh` from an isolated Linux runner, and `python3 -IB -m unittest discover -s Tests -v` for the compatibility line. The CP31 oracle is a 100-case numerical scope matrix, not a free-form answer benchmark. `unshare -Urn python3 -B Tools/bench_cp30_r1_reports.py --density 64` measures local Linux synthetic report load only. Device/build, independent cases, legacy scope and model limitations: [CP35 acceptance](CP35-INTELLIGENCE-ACCEPTANCE.md).

## CP35-R1 exact-stage validation pointers
The isolated portable candidate regression ran 301 cases on the current worker (298 pass, 3 conditional skips) and 119 on the compatibility worker (117 pass, 2 conditional skips). Re-run `unshare -Urn bash Tools/check_local_acceptance.sh` and `unshare -Urn python3 -IB -m unittest discover -s Tests -v`. Hosted native conclusions belong to the exact final Actions run. Synthetic scale uses `unshare -Urn python3 -B Tools/bench_cp35_r1_understanding.py`. Real, Linux-CPU source-selection protocol is separately evaluated by `Mac/bench_cp35_r1_understanding.py` with specifically authorised pinned assets, and does not stand in for native Mac ASR, OCR, or on-device launch validation.
