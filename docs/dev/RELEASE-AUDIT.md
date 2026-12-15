# CP10 — cloud review candidate (not a release)

Intake: [CP02 commit](https://github.com/joemaskff-blip/LifeLog-Local/commit/f00011e259eadd56d3d41aa9a1bc5df2f16f03fc), on development/0.13-local-evidence. Its [three CI jobs](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49483324073) passed. It does not vouch for Swift edits in this candidate. Exact candidate Git SHA, branch/CI status and archive hash travel in the handoff. Product version fields remain 0.12.0 until an independently approved release process. No main merge, published tag/release, installed build, live data or credentials.

## Independent review record

| Surface | Risk found | Response and evidence |
| --- | --- | --- |
| CP03 persistence | Abrupt termination after both file moves and before SQLite commit could expose an unpublished archive. | Retain prior linked JSON and Markdown and select against SQLite's committed index plus MD hash. Added deterministic crash replay; damaged output fails closed. Files opened directly outside the managed reader are not a single atomic transaction. |
| CP04 memory | Real BGE correlates some unrelated content at weak semantic scores; rebuilding the vector index may otherwise invalidate working results. | Report exact positive/negative metrics and separate chat from search; no claims of universal relevance or native inference. Check the recorded index rebuild/cancel tests. |
| CP05 path tracking | Close timestamps and matching words do not prove attention, intent, clock synchronization or cause. | Require named evidence, preserve references, cap scan, mark clock unknown and distinguish association from recorded order. |
| CP06 MT5 | A late correction or incomplete history can make decisions appear better/worse than what was known. | Strict pre-observation cutoff, single feed, immutable pre-decision fill terms, known-evidence-only rule checks and separate optional outcome. No broker connection or trading API. |
| CP07 storage | Restore claim is not proof of content, authenticity, independent destination, or safe deletion. | Verify independent disposable targets, original SHA and committed pair; corrupted backup cannot open a partial vault. Output proof is scoped, not a cleanup authorization. Automatic cleanup remains disabled. |
| CP08 concurrency | Two import workers could check the same item ID as absent then race to insert it. | Reserve SQLite writer before check. Real two-connection fixture exposes the prior UNIQUE failure, then checks duplicate no-op and conflicting data rejection. Synthetic pause/resume is not macOS sleep. |
| CP09 access | Permissions revoked during export, heuristic redaction limits, audit I/O failures. | Recheck scope after projecting and auditing, omit unapproved fields, deny on audit failure, prevent path parameters. Synthetic local stdio test tool outside app bundle; no network listener, external platform adapters, or real vault access. Audit is procedural, not tamper-proof. |
| CP10 delivery | A signed-in GitHub runner is neither a user's Mac nor Apple notarization. | Build recipe uses an ad-hoc signature, cloud smoke tests before candidate ZIP, FRESH SHA-256 manifest. Artifact upload pinned to reviewed official actions/upload-artifact v4.6.2 and scoped to the candidate branch; no GitHub Release operation. |

## Hold points before calling it a release

1. Verify the exact candidate on hosted Apple Silicon / macOS 26 and compatibility branch on macOS 15, including build, signatures, archive-reader UI, isolation and encrypted test vault restore. A queued or missing job is not a pass.
2. Test installed Apple Vision/Speech and long idle/sleep cycles only in a separately authorized isolated Apple environment. Store/app behavior, resource budgets and prompts still need true-device validation.
3. Review real-model false associations, Mandarin retrieval coverage and index restart behavior against additional withheld cases; do not fit thresholds to the current tiny held-out set.
4. Review the MT5 export contract against actual read-only terminal sources separately. Do not infer intent, broker coverage, or account facts where missing.
5. Keep synthetic MCP outside the app bundle. Production scopes, identity and tamper-resistant audit need independent validation before any real export; Notion and ChatGPT remote authorization are not implemented.
6. Do not merge main, publish 1.0, connect a real account/wallet/device, or permit deletion until separate review and authorization. See [native checklist](REAL-DEVICE-ACCEPTANCE.md).

References for fixture integration: [MCP 2025-11-25 stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [tool interface](https://modelcontextprotocol.io/specification/2025-11-25/server/tools), [candidate artifact action v4.6.2](https://github.com/actions/upload-artifact/releases/tag/v4.6.2).
## CP20 independent review boundary
Integrated reviews independently examined the CP18 gate/Notion queue and CP19 provenance; fixed post-audit grant/visibility races, misleading EMA provenance wording, reversal reporting, and late spool detection. Portable code is ready for continued audit, not a green light to ship. See [CP20 matrix](CP20-PRODUCT-ACCEPTANCE.md), [real-device checks](REAL-DEVICE-ACCEPTANCE.md) and [remaining issues](KNOWN-ISSUES.md). Require native runner evidence and a fresh comprehensive reviewer before main merge.

## CP25 research candidate

Release is paused. Verify that the screenshot artifact and signed Mac archive were built on the exact commit. Independent cloud review and tests do not replace a separate, comprehensive CP01–CP25 security/native review.

## CP30 Candidate
See [the acceptance and rollback manual](CP30-OPERATOR-ACCEPTANCE.md), [the P0–P3 register](CP30-DEFECTS.md), and [the CP01–CP25 feature evidence matrix](CAPABILITY-MATRIX.json). Candidate build uses 0.30.0 (30001) on Apple Silicon/macOS 26+, not a formal 1.0 publication. Current and macOS 15 compatibility are different builds; verify matching SHA and expected skips before making claims. No personal device/account was used.

## CP30-R1 finite candidate
[Focused acceptance, diagnostics, limitations and rollback](CP30-R1-ACCEPTANCE.md). Compare the actual Actions conclusions for the same SHA verified by all the candidate checksums. Build 30002 is distinct from the CP30 baseline. Native fixture rendering does not exercise physical lock/sleep or secure sharing with any real account. Preserve all old source, reports and backups.
