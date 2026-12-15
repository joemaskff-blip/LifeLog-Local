# LifeLog CP10 source candidate

1. Verify `shasum -a 256 -c SHA256SUMS` in Source. The handoff bundle keeps exact local Git commit, CP02 base patch and GitHub branch/run status.
2. Read [progress matrix](docs/dev/PROGRESS.md), [tested results](docs/dev/TEST-REPORT.md), [release audit](docs/dev/RELEASE-AUDIT.md), [hold points](docs/dev/KNOWN-ISSUES.md) and [native acceptance](docs/dev/REAL-DEVICE-ACCEPTANCE.md). If a branch exists, verify its actual head before work; do not release or merge.
3. Run `bash Tools/check_local_acceptance.sh` and `python3 -IB -m unittest discover -s Tests`; for Linux offline fixtures prefix with `unshare -Urn`. For real BGE only, verify the upstream locked assets from the versioned runtime manifest and run `python3 -B Mac/bench140_bge_linux.py --model-dir /absolute/synthetic-model-copy` with a disposable pinned Linux runtime.
4. Once authorized, one batched Git Tree and Commit can update the candidate branch; monitor exact GitHub CI. Branch-only Mac ZIP recipe is not a published release.
5. Do not attach the user's computer; no real data or true accounts; no automatic clearing, order submission or external transmission. Use synthetic inputs and review exact source and remaining risks.
