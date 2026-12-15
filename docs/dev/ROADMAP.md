# LifeLog Local 0.13 → 1.0 engineering roadmap

Requirement order follows the long-cycle charter. Planning numbers do not change the installed bundle version until a release gate is met. The public main at intake was b8e761cfc70ac2b0e3ac57d94eefe4cc2b435965. It has Mac bundle 0.12.0 and has a separate compatibility app (0.5). This is a synthetic-only development branch.

| Stage | Reuse | Cloud gate / remaining native gate |
| --- | --- | --- |
| 0.13 local processing | local worker, archive, recognition, provenance, CP01 recovery and read-only preview | Evidence-linked high fidelity; tests for duplicate events, partial publication, unknown inputs and disabled models; native Vision/Speech/idle still require appropriate test hardware |
| 0.14 memory retrieval | WorkerSource/memory.py and atlas.py; existing exclusions and local BGE | Synthetic quality/citations benchmark, hard negatives and review filtering; assess actual installed BGE separately |
| 0.15 paths | app intervals, activity/media links and related notes | Demonstrate type/timestamp provenance; evidence-based links never imply causality, focus or intent |
| 0.16 trade replay | normalized MT5 fills with source and coverage checks | Read-only synthetic input and strict as-of data; order lifecycle and real terminal adapters unverified; no trade execution |
| 0.17 retention | read-only preview and content hashes | Add verified/blocked states and isolated recovery evidence; default deletion off; no raw personal files |
| 0.18 long-running | incremental workers, disposable regression fixtures | Synthetic load, wait/lock, storage growth and failure metrics; actual Mac power/sleep not implied |
| 1.0 external AI | structured local archive, read-only export | User-scoped access, revocation, redaction and audit tested with mocks; not a dependency of local operation and no user-data upload |
## CP16–CP20 disposition
Portable product flows and model quality are versioned with the candidate. Native Mac runner/isolated user-device acceptance, eligible ChatGPT private tunnel, iPhone private remote flow, vault-bound Notion dispatch, passive MT5 demo and authenticated time proofs remain separate gates; no formal merge or release. Add a real-world-inspired, independently curated benchmark before treating retrieval scores as production quality.

## CP25 research candidate

Next: verify native real library acceptance, time-zone travel and category corrections UX, data export/permission management, independent natural-language benchmarks and explicit MT5/Notion/iPhone acceptance gates. No automatic deletion or intervention.

## CP30 Candidate
See [the acceptance and rollback manual](CP30-OPERATOR-ACCEPTANCE.md), [the P0–P3 register](CP30-DEFECTS.md), and [the CP01–CP25 feature evidence matrix](CAPABILITY-MATRIX.json). Candidate build uses 0.30.0 (30001) on Apple Silicon/macOS 26+, not a formal 1.0 publication. Current and macOS 15 compatibility are different builds; verify matching SHA and expected skips before making claims. No personal device/account was used.
