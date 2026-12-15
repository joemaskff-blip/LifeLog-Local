# Candidate checkpoint change log

- Restore CP01 and add the portable current-worker suite to GitHub Linux checks. Legacy and current Mac jobs stay separate.
- Preserve per-event recognized media text and evidence links; do not infer exact capture times, audio segments, speakers or contexts from a timestamp guess.
- Guard against a concurrent analysis process stealing a live archive claim. Test a late event, worker exit and replay.
- Respect memory review decisions in nearby suggestions. Add a repeatable retrieval benchmark with hard negatives and citations.
- Add an evidence-only two-day paths view; timestamp order across devices does not prove synchronization or causation.
- Add single-feed no-future replay context and a standalone fail-closed retention evaluator, both tested synthetically. Neither places trades, reads cloud data, or deletes anything.
- Bound legacy unmount retries, rechecking volume ownership every time; never force unmount.

## CP03–CP10 source candidate

- Gate archived reads on committed SQLite digest and both derived file hashes; preserve the most recent committed pair through crash recovery.
- Keep live vectors during resumable staged rebuilds. Add verified real-BGE Linux harness and negative diagnostics.
- Include dated learning-note evidence and project sources in read-only activity paths.
- Reconcile normalized MT5 lifecycle observations against fill coverage, separating predecision data from later outcomes and unsupported intent.
- Add an isolated raw/derived restore proof tool; reject alias and manifest mismatches. No mutator.
- Lock concurrent outbox replay at the writer boundary; add portable media soak and process pause/resume.
- Add explicit-only local synthetic MCP/JSON/Markdown projection tests with revocation and audit. The app bundle does not contain this development tool.
- Add candidate branch-only archive/signature test recipe and scoped Actions artifact; do not publish a GitHub Release.
