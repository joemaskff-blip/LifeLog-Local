# Candidate test evidence

Environment: Linux x86_64 hosted cloud, Python standard library, isolated temporary HOME and network namespace (`unshare -Urn`); no user files, connection, model weights or broker sessions.

| Suite | Passed | Skipped |
| --- | ---: | ---: |
| Current Worker via `Tools/check_local_acceptance.sh` | 84 | 1 model-enabled case |
| Compatibility via `python3 -IB -m unittest discover -s Tests` | 114 | 2 Apple hdiutil cases |

All selected non-skipped cases passed. Logs and JSON metrics accompany the source checkpoint. The second-worker test failed against recovered CP01 (the competing worker returned success), then passed after holding one filesystem lock before claiming work and replaying a late import without losing it. Review re-entry paths are separate from discovery filters. Replay tests mutating future values, future revisions and exact-cut timestamps compare the full result, not just visible count.

Fixed small retrieval corpus: 10 keyword cases, micro recall@5 and precision@5 each 1.0, 12/12 selected citations, no hits for the three negatives. This is a regression gate, not a general accuracy estimate; actual BGE synonyms were skipped.

Synthetic scale (`Tools/benchmark_local_pipeline.py`, 24 notes/day; single measurements, no real data, Mac UI, OCR, speech or model):

| Days / records | Import | Archive generation | Exact query | Peak process RSS | DB | Derived archive |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 7 / 168 | 2.4 ms | 18.2 ms | 3.7 ms | 20.6 MiB | 216 KiB | 270 KiB |
| 90 / 2160 | 31.1 ms | 171.6 ms | 45.6 ms | 24.4 MiB | 1.15 MiB | 3.39 MiB |
| 365 / 8760 | 161.3 ms | 699.5 ms | 208.7 ms | 41.5 MiB | 4.26 MiB | 13.75 MiB |

All generated days verified; identical re-import added zero. Idle no-op measured 0.54 ms on the 365-day fixture. This is Linux worker throughput, not Mac steady-state energy, sleep/wake, GUI or continuously running memory.

GitHub CP01 source run [49482293698](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49482293698) verified Linux; macOS 15 detach error analyzed in KNOWN-ISSUES. This report cannot speak for CI or device runs on a different commit.
