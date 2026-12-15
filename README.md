# LifeLog Local 0.12.0

[简体中文](README.zh-CN.md) · **[Download for Mac](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-macOS-arm64.zip)** · [Release notes](https://github.com/joemaskff-blip/LifeLog-Local/releases/tag/v0.12.0) · [Agent handoff](docs/AGENT-HANDOFF.md)

LifeLog brings Mac activity, iPhone notes, recordings, screenshots and saved articles into an encrypted timeline on your Mac. Ask a question in Chinese, then open the cited records to check the answer.

**Apple Silicon · macOS 26+ · Simplified Chinese interface**

## Development preview: 0.40.0 · Build 40002

The public release linked above is still **0.12.0**. The 0.40.0 candidate previews source-linked local answers and reports that show what was observed and what is still unknown.

![Native LifeLog 0.40.0 conversation using synthetic records, with source references](docs/images/cp40-r1-conversation.png)

[See the report screenshot, validation results, and limitations](docs/CP40-R1-PREVIEW.md). The screenshot is from the Apple Silicon candidate and uses synthetic data.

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

1. Install Apple Command Line Tools with `xcode-select --install` if needed. Back up your existing vault, then quit and lock the previous version.
2. Unzip the [Mac installer](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-macOS-arm64.zip) and run `Install.command`. It installs under `~/Applications/LifeLog-0.12.0/`. The app is ad hoc signed and not notarized by Apple. If macOS blocks it, follow the [source build instructions](Mac/README.md).
3. For semantic search and AI summaries, run `install-bge.command` and `install-qwen.command` from the extracted folder. Skip models already installed. The scripts download weights over the network. Inference runs locally.

**Privacy.** Your chosen iCloud folder may sync files between devices. Pause Dia capture before private browsing. Sensitive-page filters can miss content. Hiding a memory affects future retrieval. Existing conversations and backups keep their earlier contents.

## For developers and agents

Start with the **[agent handoff](docs/AGENT-HANDOFF.md)** or [download it from the release](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/AGENT-HANDOFF.md). The current app lives in [Mac/](Mac/). Build with `bash Mac/Start.command --build-only` from the repository root. The [development guide](Mac/README.md) covers the 49 regression tests and synthetic smoke tests.

[Source ZIP](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/LifeLog-0.12.0-Source.zip) · [SHA-256 checksums](https://github.com/joemaskff-blip/LifeLog-Local/releases/download/v0.12.0/SHA256SUMS) · [Historical guide and offline demo](docs/history/0.5.en.md) · [MIT license](LICENSE)
