# LifeLog Local · Long-cycle development handoff

- GitHub branch: https://github.com/joemaskff-blip/LifeLog-Local/tree/development/0.13-local-evidence
- Public main base: b8e761cfc70ac2b0e3ac57d94eefe4cc2b435965. First restored CP01 branch commit: afc8179ed778c404eabab8e5631df49622fb641c.
- The candidate source archive includes exact snapshot metadata and patch. Verify `shasum -a 256 -c SHA256SUMS`. Start with `docs/dev/PROGRESS.md`, `docs/dev/TEST-REPORT.md` and `docs/dev/KNOWN-ISSUES.md`.
- Repeat synthetics with `bash Tools/check_local_acceptance.sh` and `python3 -IB -m unittest discover -s Tests`. Use `unshare -Urn` ahead of each command on Linux where supported.
- For the exact next steps see `docs/AGENT-HANDOFF.md`. Do not connect the user device or read/write any live data, enable deletion, link actual external accounts, or install a candidate on the user's Mac.
