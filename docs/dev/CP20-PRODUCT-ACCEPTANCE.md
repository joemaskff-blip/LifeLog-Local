# CP16–CP20 product acceptance / 产品验收

This is an integration source candidate, not formal 1.0. The development branch is `development/cp16-20-product-candidate`. Match fetched SHA and Actions head to the delivered archive. No real library, accounts, or user device were used.

| Flow | What was exercised | Remaining gate |
| --- | --- | --- |
| A: capture → archive → evidence | Isolated worker processes imported fixture inbox records twice, regenerated the committed archive, queried memory, returned the same evidence ID and original text/hash. The mixed-day fixture also exercises mock OCR/voice and all original checks. | Real iPhone/Shortcut, OCR, speech and browser permission; ordinary resource/power behavior. |
| B: authorization → external AI → revocation | Fixed bundled helper, expiring grants and scope; actual stdio subprocess bridge and seven bounded views of operator-approved archive facts, plus post-audit current review/mount/grant revalidation. | Native Swift interaction and mounted-vault behavior; eligible OpenAI workspace and actual tunnel; iPhone account/transport. Notion mock queue is opt-in standalone and not an automatic sync. |
| C: passive MT5 → review | Receipt parser, account isolation, immutable spooling, restart/late delivery, no second plaintext ledger through the product path, nearest observed pre-cut quote and M5/M15/H1 closed/developing EMA20, reversal vs separate fills. | MetaEditor/Windows or authorized demo terminal, end-to-end protected transfer and mounted Mac. Full protection history, reliable R/P&L and motive/decision quality not derived from partial data. |
| D: interrupted archive → recover | Fault-injected partial archive, database/file mismatch, duplicate recovery, stale locked session, and late spool retries in synthetic workers. | Native sleep/wake, disk pressure, long unattended runs. |
| E: backup → empty target → provenance | Fresh location simulated backup/restore and validation: same committed report, approved evidence and original SHA; incomplete restore must refuse query. | macOS encrypted backup/restore runner and real supported app-to-app migration. Simulated copy is not encryption proof. |

## Reproduction

Run on an isolated checkout, never against user data:

```sh
sha256sum -c SHA256SUMS
unshare -Urn bash Tools/check_local_acceptance.sh
unshare -Urn python3 -IB -m unittest discover -s Tests -v
python3 -IB Tests/replay.py
python3 -IB Tests/mixed_day.py
node Tests/test_preview.js
unshare -Urn python3 -IB Tools/bench_rc_soak.py --media 2048 --cycles 128
```

The worker harness covers tests in the schema/version list; real BGE/Qwen require separate scripts, pinned verification, and a disconnected runtime. Follow `Mac/cp17_offline_linux.py` and the benchmark `--help` entry points and never pack weights. For the CPU and RSS logs, see [test report](TEST-REPORT.md); do not infer Mac battery or memory from Linux. The optional Qwen model was not kept resident after requests.

## Review found and fixed

- The gate used to compare a test's temporary spelling to its physical path. It now permits only the system aliases and the test harness stages on a canonical directory. Replaced directory identity, arbitrary aliases, out-of-scope queries, and stale post-audit visibility still fail closed.
- The older tunnel stdio launcher's isolated imports and installed helper path are now exercised with actual processes.
- A day-based spool seal could hide MT5 records delivered late. A new file atomically published to a previously scanned shard invalidates its stamp; backlog checks rotate. No automatic removal. EMA links label which specific observations are cited, and a reversal does not invent two fills.
- Real Qwen returned a structured abstention that previously could fall through to an irrelevant excerpt. Explicit abstention and mixed historical/conflict results now remain visibly inconclusive.

## Release blockers and privacy

Do not turn on network sharing, automated deletion, real Notion dispatch or a trading account for build verification. Native runners cannot validate permission prompts on devices or prove eligibility to use a private ChatGPT tunnel on iOS. Treat in-record text as content only. The opt-in typed projection is a literal search of individually approved excerpts, not the full local BGE search. No endpoint is exposed by the app. Notion destination privacy is operator-attested in this iteration; verify it independently before enabling live dispatch. Transmitted copies cannot be recalled just by revoking the local token.
