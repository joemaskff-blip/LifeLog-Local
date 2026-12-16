**当前候选为 [CP40-R2 · Build 40003](docs/dev/CP40-R2.md)。** 旧版交接记录仅供历史查阅。

# LifeLog CP11–CP15 source candidate

- Base: 146ead7019b0c246858f10f640899989e94ba6e5, previous development/1.0-rc-candidate. Candidate branch for this round: development/cp15-core-integration. Verify the live branch SHA and exact Actions status before acting; an archived source snapshot is safe fallback.
- Verify `shasum -a 256 -c SHA256SUMS` in Source. Read `docs/dev/PROGRESS.md`, `docs/dev/TEST-REPORT.md`, `docs/dev/CP15-SECURITY.md`, and `docs/AGENT-HANDOFF.md`.
- Re-run with `unshare -Urn bash Tools/check_local_acceptance.sh` and `unshare -Urn python3 -IB -m unittest discover -s Tests` on Linux. The CP11 model bench is separate: `PYTHONPATH=<verified-runtime> OPENBLAS_NUM_THREADS=1 unshare -Urn python3 -B Mac/bench_cp11.py --phase held-out --policy Mac/fixtures/semantic_cn_v1.policy.json --model-dir <verified-model>`. Use fixed artifact hashes in `Mac/bench140_bge_linux.py`; no weights in the ZIP.
- Docs and ZIP are not authorization to connect real accounts or user's computer. No auto-deletion, order execution, forced main merge or formal release. Preserve the independent test split and unresolved known issues.

## CP20 candidate
- Base: CP15 `03dc143e99de011bbe885dee5912a32c252fe4b0`; use newest verified `development/cp16-20-product-candidate`.
- Portable acceptance: [CP20 product matrix](docs/dev/CP20-PRODUCT-ACCEPTANCE.md), [test report](docs/dev/TEST-REPORT.md), [external operator controls](docs/validation/0.22-typed-local-views.md), [MT5 deployment and limits](docs/validation/0.16-mt5-passive.md).
- Restore from archive Source or apply the included binary-safe text patch at the documented base; verify manifests first. Preserve the frozen benchmarks and independent split. Exact Actions run/head and actual user-device acceptance must be verified separately. No main merge, formal release, private connection or automatic deletion authorized.

## CP25 handoff
Use `development/cp21-25-research-engine` exact GitHub HEAD (baseline db4994c); verify that the matching Actions run and each artifact belong to that SHA. Full portable sources, a binary-safe patch and reproducible evidence are in the candidate source ZIP. Start at `docs/dev/CP25-PRODUCT-ACCEPTANCE.md`, `Tools/check_local_acceptance.sh`, and the CP21–25 validation documents. Native CI renders synthetic screenshot files; it is not user-device acceptance. No formal release, main merge, real-account access, automatic deletion or automatic intervention.

## CP30 cloud handoff
Baseline cp21-25-research-engine @ 7b4f462fefe070b205d45d4c174bd5b0292d7f8f (CI 49499232806). Use exact latest HEAD on `development/cp26-30-final-candidate`; archive SHA and CI are the independent candidate's even when target already has CP25 files. Check the CP30 matrix, P0–P3 register and device acceptance before merging. Deleted, locked, corrected, truncated, uncertain, protocol-only, runner-only and identity-unverified states must remain separate. Data never leaves the vault automatically. No formal merge, release, install or production migration authorized.
