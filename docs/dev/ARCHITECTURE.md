# Development architecture

- Current app entry point: Mac/Start.command and Mac/Source/Sources. The installed app packages Mac/WorkerSource into its resources; do not edit a generated app bundle.
- Data pipeline: lifelog.py handles read-only input, immutable digest-addressed objects, file-state checks and local SQLite. analysis.py owns recognition results and Markdown/JSON daily derived artifacts. layers.py assembles deterministic groupings and the read-only preview. memory.py and atlas.py own derived search, memory, review and chat. Keep raw evidence, recognized text, deterministic grouping and model interpretations separate.
- Root Core, Sources and Tests are a separate compatibility line. Avoid counting its green checks as current macOS app coverage.
- Existing vault migration is additive. New derived caches are rebuildable; tests never load the user's vault. Build jobs are source/read-only and use fixtures.
