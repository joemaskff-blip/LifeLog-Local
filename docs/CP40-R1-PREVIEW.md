# LifeLog Local 0.40.0 · Build 40002

[简体中文](CP40-R1-PREVIEW.zh-CN.md) · [Project home](../README.md) · [Candidate source](https://github.com/joemaskff-blip/LifeLog-Local/commit/e07b9bc7bc3b8afb41c44447004013fc5529797f)

**Development preview · Apple Silicon · macOS 26+ · Simplified Chinese UI**

LifeLog is a local-first activity journal. It brings selected activity and personal records together in an encrypted library on your Mac, so you can look up what you saved and see the source behind an answer. The public release remains [0.12.0](https://github.com/joemaskff-blip/LifeLog-Local/releases/tag/v0.12.0); Build 40002 is a separate, ad-hoc-signed candidate and is not notarized by Apple.

## Ask a question and check the source

The candidate can connect a local answer to cited notes or other records. This screenshot shows the observed activity and a saved note with source references. It uses synthetic data from the native macOS build.

![Native LifeLog conversation showing 32 minutes of observed activity, a synthetic note, and three referenced sources](images/cp40-r1-conversation.png)

## Read a report without filling in the gaps

The compact report shows observed time, coverage and unknown periods separately. Unobserved time is not zero, and foreground time does not measure attention. This native screenshot also uses synthetic data.

![Dark-mode native LifeLog report separating observed foreground time, six covered days, and one uncovered day](images/cp40-r1-report.png)

## What was verified

- [Build 40002 CI](https://github.com/joemaskff-blip/LifeLog-Local/actions/runs/49577919229) passed on Linux, the macOS 15 compatibility target, and the native macOS 26 Apple Silicon target. The native job checked a disposable encrypted library, signed app integrity and DMG mounting. macOS 15 compatibility checks are not installation support for Build 40002.
- On 32 held-out synthetic long documents, pinned Qwen 1.7B retained **64 of 224 labeled evidence points (28.57%)**, up from 32 of 224 (14.29%). The 85% target was not met. This measures retention of original evidence, not overall understanding or summary quality.
- A new set of 36 complex Chinese queries reached **40.85% Precision@5**; 4 of 10 no-answer queries still returned irrelevant results. Inspect the original before relying on a retrieved answer.
- User-library migration, long-run Mac resource use and real MT5 collection were not verified in this round. External access is opt-in; automatic deletion remains off.

These screenshots are previews of the candidate. They are not screenshots of the currently published 0.12.0 download.
