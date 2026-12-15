# CP10 — executed tests and model / load data

Environment: disposable Linux x86_64, network denied for test runs using `unshare -Urn`, no installed user app or personal material. Simulated adapters are marked as such. Downloaded public model/runtime were verified and installed separately; no model weights are included in the repository or checkpoint.

| Command / suite | Actual result |
| --- | --- |
| `unshare -Urn bash Tools/check_local_acceptance.sh` | 111 selected: **110 pass**, 1 optional Qwen case skipped |
| `unshare -Urn python3 -IB -m unittest discover -s Tests` | 116 selected: **114 pass**, 2 hdiutil-native cases skipped |
| Replay, mixed day, Node preview | Pass; 1,000 replay files/500 sessions with zero duplicates, mixed restore passed, 18 fixture web records |
| CP03 fault injection | Forced exit after two renames repro on source; committed old pair remained readable after repair; repeated replay completed |
| CP06 lifecycle + point-in-time tests | 14 pass including unchanged predecision packet despite future revisions and corrupted outcome coverage |
| CP07 isolated restore + proof | 3 pass; refuses corrupt raw, mismatched manifest, symlink source, and tampered derived record |
| CP09 fixture MCP/JSON/Markdown | 6 pass; expiry, policy replacement at mid-request, tampered projection, unsafe audit path, no write tool |

## Real-model benchmark

Pinned BGE revision `75c43b069aac4d136ba6bc1122f995fedcfd2781` (see `Mac/runtime/fetch.sh` and checked model/vocab SHA-256) executed with CPU ONNX Runtime 1.32.0 and NumPy 2.5.5. `Mac/bench140_bge_linux.py` is the real Linux compatibility harness, not the native Apple helper. Fixed keyword suite recall@5, precision@5, MRR and citation accuracy each 1.0; 0/3 keyword negatives returned any rows. Fixed real semantic positive was rank 1 with 1/1 correct citation; held-out negatives had 1/3 search false positives and 0/3 chat citation false positives. No claim these small suites estimate general accuracy. Rebuild produced the same 9 vectors byte-for-byte, staging marker cleared, one new document updated the index to 10/10. Simulated inference errors were separate failure-path tests that preserved the existing index.

## Linux scale / smoke load

| Fixture | Ingest | Archive / index | Point lookup | Peak worker RSS |
| --- | ---: | ---: | ---: | ---: |
| 7 days, 168 notes | 2.1 ms | 15.7 ms | 3.2 ms | 19.7 MiB |
| 90 days, 2,160 notes | 28.8 ms | 177.7 ms | 44.9 ms | 23.8 MiB |
| 365 days, 8,760 notes | 137.1 ms | 711.9 ms | 195.1 ms | 41.4 MiB |
| 1,024 synthetic PNG, 128 no-op loops | 429 ms | 839 ms fixture adapter | idle p95 1.82 ms | 34.1 MiB |
| 2,048 synthetic PNG, 512 no-op loops | 864 ms | 3,021 ms fixture adapter | idle p95 2.73 ms | 49.5 MiB |

Raw-media checks had no real speech or image recognition; unchanged source hashes, no duplicated events or new fixture-engine calls on the stabilized repeats, and no observed DB growth across idle loops. Expanded loop steady RSS samples were 27.6 MiB. These are single-host bounded synthetic measurements (not 365 days running, wall-clock lifetime proof, hardware power, operator interaction, or memory leak guarantees). Full JSON results are packaged with the logs.

## GitHub and build gate

The exact remotely verified CP02 had three successful jobs. A candidate branch build will run portable checks, current macOS build/signature and disposable vault smoke tests, and a separate legacy job. Upload on that branch only after those current-build checks. Verify exact head and Actions result after a write is authorized; do not infer a run or build from the recipe or prior baseline.
