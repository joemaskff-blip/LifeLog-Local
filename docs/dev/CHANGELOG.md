# Candidate checkpoint change log

- Restore CP01 and add the portable current-worker suite to GitHub Linux checks. Legacy and current Mac jobs stay separate.
- Preserve per-event recognized media text and evidence links; do not infer exact capture times, audio segments, speakers or contexts from a timestamp guess.
- Guard against a concurrent analysis process stealing a live archive claim. Test a late event, worker exit and replay.
- Respect memory review decisions in nearby suggestions. Add a repeatable retrieval benchmark with hard negatives and citations.
- Add an evidence-only two-day paths view; timestamp order across devices does not prove synchronization or causation.
- Add single-feed no-future replay context and a standalone fail-closed retention evaluator, both tested synthetically. Neither places trades, reads cloud data, or deletes anything.
- Bound legacy unmount retries, rechecking volume ownership every time; never force unmount.
