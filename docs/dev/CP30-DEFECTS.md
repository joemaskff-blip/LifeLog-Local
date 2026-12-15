# CP26 review register / CP30 disposition

The CP25 baseline green CI runner is [49499232806](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49499232806), commit `7b4f462...`. It did not cover a user device or real accounts. [Machine-readable CP01–25 matrix](CAPABILITY-MATRIX.json) refers to actual source and the exact baseline test surface.

| Severity | Reproduced risk or product limit | Candidate disposition |
| --- | --- | --- |
| P0 | Restore interrupted before durable validation could leave a destination in a partial state; unrelated mount/session changes can invalidate presentation authorization. | Discard/retain evidence safely without publishing an openable partial destination; verify independent restore in disposable storage. Native screen content is wrapped by mount/activity checks; a lock event tears down the content. Physical lock, reconnect and interrupted APFS migration still need device testing. |
| P1 | Last-only periodic snapshot lost old derived versions; hidden/excluded sources were not guaranteed to invalidate historical content and UI export. | Immutable per-range v2 revisions with proof snapshots, stale reads filtered instead of exposed, a persistent local queue, and rechecking the reviewed digest before file export. Existing original documents never changed. |
| P1 | Reporting could suggest a real duration trend where different days or completeness were observed. | Same-transaction weekday-paired comparison checks known cells, scope, truncation and count. Display only the observed difference on valid aligned pairs and never call it actual change or focus. |
| P1 | Strongly similar sources and quote clipping can convey a misleading condition/negation. | See CP27 source grounding and fixed holdouts; do not promote good synthetic results to comprehensive recall/intent. |
| P1 | Sums of MT5 P&L on partly known data would imply account-level coverage. | Opt-in separately observed components only; no net-performance or R claims; metadata never reaches pre-decision context. |
| P2 | Mobile/desktop clock alignment, real screenshot/OCR and continuous idle/power resources unverified. | Scope and device acceptance documented separately; no artificial date corrections. |
| P2 | Mac CI emitted SQLite connection finalizer warnings. | Tracemalloc isolated two fixture allocations; explicitly close owners and rerun with warnings enabled. |
| P2 | A saved, approved analysis bundle is not a remote Data or Notion deployment. | Tighten local gates and explicitly keep real external activation as a separate opt-in test. |
| P2 | Five-year dense period can exceed bounded scan ceiling. | Measured bounded cap now covers the 72-item/day fixture; still refuse a misleading comparative delta for larger truncated workloads. No extrapolation. |
| P3 | Candidate binary advertised the old 0.12.0 build. | Metadata set to 0.30.0 build 30001; exact native executable version must match in candidate CI. No formal release. |
