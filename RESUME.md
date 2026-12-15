# LifeLog CP11–CP15 source candidate

- Base: 146ead7019b0c246858f10f640899989e94ba6e5, previous development/1.0-rc-candidate. Candidate branch for this round: development/cp15-core-integration. Verify the live branch SHA and exact Actions status before acting; an archived source snapshot is safe fallback.
- Verify `shasum -a 256 -c SHA256SUMS` in Source. Read `docs/dev/PROGRESS.md`, `docs/dev/TEST-REPORT.md`, `docs/dev/CP15-SECURITY.md`, and `docs/AGENT-HANDOFF.md`.
- Re-run with `unshare -Urn bash Tools/check_local_acceptance.sh` and `unshare -Urn python3 -IB -m unittest discover -s Tests` on Linux. The CP11 model bench is separate: `PYTHONPATH=<verified-runtime> OPENBLAS_NUM_THREADS=1 unshare -Urn python3 -B Mac/bench_cp11.py --phase held-out --policy Mac/fixtures/semantic_cn_v1.policy.json --model-dir <verified-model>`. Use fixed artifact hashes in `Mac/bench140_bge_linux.py`; no weights in the ZIP.
- Docs and ZIP are not authorization to connect real accounts or user's computer. No auto-deletion, order execution, forced main merge or formal release. Preserve the independent test split and unresolved known issues.
