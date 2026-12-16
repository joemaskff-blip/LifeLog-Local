**[CP40-R2 · Build 40003](docs/dev/CP40-R2.md)** is the current stability candidate. Ad-hoc signed, unnotarized. Older screenshots and handoffs are historical.

# LifeLog Local 0.40.0 · candidate

[简体中文](README.zh-CN.md) · [Candidate installation and verification](docs/dev/CP35-R2-INSTALL-ACCEPTANCE.md) · [Agent handoff](docs/AGENT-HANDOFF.md)

LifeLog brings Mac activity, iPhone notes, recordings, screenshots and saved articles into an encrypted timeline on your Mac. Ask a question in Chinese, then open the cited records to check the answer.

**Apple Silicon · macOS 26+ · Simplified Chinese interface**

## Ask about a project

Try `星河项目` to find a project by name. In this example, a note describes a planned search test and an article describes offline retrieval. Click either numbered card to see the original. Follow up with `第一条的原文` to revisit the first source.

![LifeLog chat in light mode showing a project note and an article with two numbered source cards](docs/images/assistant-0.12.0.png)

*Both screenshots use synthetic records. Here LifeLog shows search excerpts because it could not verify a model summary.*

## Find connections across days

Open **记忆与洞察** to see which topics recur and how many days and sources they span. Expand a group to inspect the evidence. You can correct, hide or exclude a derived memory while keeping the original record.

![Memory and insights in dark mode grouping plans, a project spanning two days and development topics](docs/images/knowledge-0.12.0.png)

| Feature | What you can do |
| --- | --- |
| Local chat | Search first, then let Qwen select excerpts checked against the evidence. Save, archive and resume conversations. |
| Search | Combine keywords and BGE similarity with date ranges and source filters. Search OCR, speech transcripts and Apple Vision labels. |
| Reviews | Compare daily, weekly and monthly activity. Check possible unfinished plans against the original notes. Foreground time is an estimate. |
| Capture and storage | Import iPhone files through a folder you choose. Enable Dia article capture for selected HTTPS hosts. Monitor background jobs and preview storage cleanup. |

## Install

1. Back up your vault and quit and lock the previous app.
2. Open the candidate DMG, drag LifeLog to Applications, and choose Replace if asked. Use only `/Applications/LifeLog.app` for day-to-day use. For the fallback ZIP, unzip and drag the app to the same place.
3. Open from Applications and check the build. No terminal or install script is needed; leave matching models in place.

The candidate is ad hoc signed and not notarized. If macOS blocks it, wait for an appropriately signed and notarized build. Do not use the historical 0.12 versioned installer. See [upgrade, rollback and verification](docs/dev/CP35-R2-INSTALL-ACCEPTANCE.md).

**Privacy.** Your chosen iCloud folder may sync files between devices. Pause Dia capture before private browsing. Sensitive-page filters can miss content. Hiding a memory affects future retrieval. Existing conversations and backups keep their earlier contents.

## For developers and agents

Start with the **[agent handoff](docs/AGENT-HANDOFF.md)** or [read the historical 0.12 handoff](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/AGENT-HANDOFF.md). The current app lives in [Mac/](Mac/). Build with `bash Mac/Start.command --build-only` from the repository root. The [development guide](Mac/README.md) covers the regression and synthetic smoke tests.

[Historical 0.12 source ZIP](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-Source.zip) · [Historical 0.12 checksums](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/SHA256SUMS) · [Historical guide and offline demo](docs/history/0.5.en.md) · [MIT license](LICENSE)
