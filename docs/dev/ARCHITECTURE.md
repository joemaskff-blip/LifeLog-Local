# Development architecture

- Current app entry point: Mac/Start.command and Mac/Source/Sources. The installed app packages Mac/WorkerSource into its resources; do not edit a generated app bundle.
- Data pipeline: lifelog.py handles read-only input, immutable digest-addressed objects, file-state checks and local SQLite. analysis.py owns recognition results and Markdown/JSON daily derived artifacts. layers.py assembles deterministic groupings and the read-only preview. memory.py and atlas.py own derived search, memory, review and chat. Keep raw evidence, recognized text, deterministic grouping and model interpretations separate.
- Root Core, Sources and Tests are a separate compatibility line. Avoid counting its green checks as current macOS app coverage.
- Existing vault migration is additive. New derived caches are rebuildable; tests never load the user's vault. Build jobs are source/read-only and use fixtures.
## CP20 integration
The durable archive remains the local source of truth; retrieval and Qwen work from indexed evidence, and external views are projections of the validated day archive bounded by explicit user consent. The settings panel invokes local signed-bundle helpers, not a public daemon. MT5 transports untrusted append-only packets to an explicit mailbox; the synchronized worker validates timing and source, writes the ledger only inside the active encrypted vault, and frames trade context from records observed before the proxy cutoff.

## CP25 research candidate

The source of truth remains SQLite items/verified archived objects and current review state. CP21 looks up authoritative observed intervals plus per-day fingerprints, CP22/23 project the same metrics, CP24 releases separately approved aggregate files, and CP25 holds prospective plans and queries the same day series. Derived caches and reports are stored in the same encrypted vault, not parallel databases.

## CP30 Candidate
See [the acceptance and rollback manual](CP30-OPERATOR-ACCEPTANCE.md), [the P0–P3 register](CP30-DEFECTS.md), and [the CP01–CP25 feature evidence matrix](CAPABILITY-MATRIX.json). Candidate build uses 0.30.0 (30001) on Apple Silicon/macOS 26+, not a formal 1.0 publication. Current and macOS 15 compatibility are different builds; verify matching SHA and expected skips before making claims. No personal device/account was used.
