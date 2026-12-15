# CP11–CP15 independent review checklist

The CP10 intake is 146ead7019b0c246858f10f640899989e94ba6e5, [its three GitHub Actions jobs](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49487292185) passed and an ad-hoc signed ZIP was retained. That artifact is not a test of the CP15 changes. This candidate is a separate development branch, not a formal version bump, external deployment or release.

## Data flow and trust boundaries

1. Raw evidence stays in the local encrypted vault. Its archive reader resolves only indexed, committed MD/JSON. The CP12 sidecar obtains bounded, scoped counts, not excerpts or raw IDs, via a real read-only SQLite transaction (or refuses the request). No caller-supplied SQL, path, process PID, source command or remote base URL. File and mount checks protect expected deployed conditions, not an attacker who already controls the same local OS user.
2. CP12 is opt-in, short-lived, locally revocable. Bounded process lock/limiter protects against excess requests. Audit is local and sanitized, not tamper-evident. Revocation cannot unsend a response that has already left the machine. Mac settings shows controls/status instructions only, not secrets or remote setup.
3. CP13 uses the documented OpenAI private outbound tunnel configuration, passing fixed stdio commands. It does not start/associate a tunnel, accept requests on a public listener or sign into an account. A mock provider and actual synthetic local CLI prove the protocol boundaries. When real deployment is approved, supported workspace/plan authorization and host online state are separate. Only counts leave the test projection; user's actual memory is not wired in.
4. Notion is fixed-origin, TLS, scoped append only, no redirects, automatic overwrites or deletions. Commit a durable intent before append; uncertainty requires reconciliation or review, never blind retry. Scoped revocation stops future local sends but previous third-party copies remain for separately approved review. An in-flight request can still have been read by the already-authorized third party.
5. MT5 collector has no order execution route, no credentials and no outward access. Queue/sequence/time/offset proofs and availability limits matter much more than guessed precision. Delay/gap/unknown order history cannot be promoted into observed predecision context. Broker staging is local and requires separate protection/permission decisions if actually used.
6. Memory remains evidentiary. Independent holdout projects and queries are never used for calibration. Synthetic and cloud Linux scores do not guarantee macOS behavior or user-level accuracy; preserve false positives and measurement caveats.

## Review holds

- Independently inspect the CP11 development/holdout construction, nuisance replay and false retrieval distribution. Verify correction/exclusion reaches snippets, related evidence, exports and dialogue; do not infer that all contradictions are fully resolved.
- Execute CP12 live identity/lifecycle only on authorized disposable Apple Silicon vaults. Check simultaneous revoke/sleep/lock, concurrent readers and migration conflicts. CP12's one-shot implementation intentionally publishes no server endpoint or long-running launch agent.
- Confirm private tunnel workspace and user eligibility on supported ChatGPT web, then run only a minimum authorized count query on a synthetic Mac vault. iPhone local discovery and online fallback are separate. Don't install through a mobile endpoint assumption.
- Confirm OAuth scopes, Notion generated parent's idempotent delivery, timeouts and manual-edit preservation using a sandbox workspace before any real sync.
- Compile MQL5 in authorized MetaEditor and verify simulated event ordering, reconnect gaps, broker/DST mapping, partial closures, terminal caps, and absence of any order APIs. Cloud adapter tests are not native compilation.
- Validate exact CP15 Mac CI and build artifact plus native smoke. No notarization, real user-device acceptance, deletion, main merge or 1.0 publishing in this round. See [integration notes](../validation/0.21-external-adapters.md) and [native gates](REAL-DEVICE-ACCEPTANCE.md).
