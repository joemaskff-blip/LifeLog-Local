# LifeLog Local 0.12.0

[Current Mac source, installation and handoff](Mac/README.md) · [简体中文](README.zh-CN.md)

On Apple Silicon with macOS 26+, run `bash Mac/Start.command`. This release adds local Qwen chat with source citations, BGE search, editable memory, daily/weekly/monthly insights and opt-in Dia article capture. See the linked instructions for model setup. Back up and lock your vault before changing versions.

## Legacy 0.5 demo and compatibility build

The documentation below describes the original 0.5 interface and older macOS build. On Apple Silicon with macOS 26+, the root launcher selects 0.12.0.

![LifeLog Local — A private timeline for macOS](docs/images/cover.svg)

<p align="center">
  <a href="README.zh-CN.md"><strong>简体中文</strong></a> ·
  <a href="#try-the-demo">Offline demo</a> ·
  <a href="#build-the-mac-app">Build on Mac</a> ·
  <a href="FORMAT.md">File formats</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

**LifeLog Local** brings Mac app activity, quick notes and files you save from iPhone into one searchable timeline. It runs on your Mac without an account, a server or an AI subscription.

把 Mac 上写的随记和 iPhone 上保存的内容放到同一条时间线。日常记录可离线使用。[查看中文介绍与安装说明 →](README.zh-CN.md)

**New in 0.5** · Write a note at the bottom and press Return to save it to today. Press ⌘N to focus the composer and ⌘F to search. Notes sit on the right, device events on the left. Collapse the sidebar for a quieter view. The Mac app follows your appearance and Reduce Transparency settings.

![LifeLog Local in light mode showing Mac notes and iPhone events in chronological context](docs/images/timeline.png)

*SwiftUI dashboard with 18 simulated events. The interface and daily reports are in Simplified Chinese. 0.5.0 source preview · [macOS 13+](#build-the-mac-app) · [Build checks](https://github.com/joemaskff-blip/LifeLog-Local/actions/workflows/checks.yml) · [MIT](LICENSE)*

## Find something you saved

You saved an article on your phone in the morning and made a quick note on your Mac that afternoon. Which app was it in? Open **搜索记录** in the sidebar and search for `阅读` (“reading”) to bring the original share, the note and two app events together. The sidebar keeps the full day's totals.

![Dark mode search for 阅读 showing four matching notes, shares and app events](docs/images/search.png)

| What you can do | How it works |
| --- | --- |
| Reconstruct a day | Opt into foreground app tracking. LifeLog pairs open and close events and counts overlapping intervals once. Unpaired events remain visible. |
| Review incoming files | Choose a dedicated folder for iPhone files. Review shares and media before archiving. Run Apple Vision locally on individual images when needed. |
| Take your data with you | Export the whole day as searchable HTML, Markdown, JSONL and original files. Keep an encrypted backup and test recovery in a fresh directory. |

## Try the demo

**[Download the source ZIP](https://github.com/joemaskff-blip/LifeLog-Local/archive/refs/heads/main.zip)**, unzip it and open `docs/demo.html` in a browser. No install is needed for the offline report. Search for `五分钟 位置` to find one note from 15:10. Clear the search to see all 18 entries.

The example includes one unmatched event. Maps opened at 18:24, but no close event arrived. LifeLog leaves that interval out of the duration estimate.

<details>
<summary>Reproduce the demo and check duplicate handling with Python 3.9+</summary>

Run from the project root. The generated HTML includes Mac and phone events. The commands import just the ten phone files into a separate temporary plaintext database.

```sh
DEMO="$(python3 -B Tests/make_demo.py)"
STORE="$(mktemp -d)"
python3 -I -B Core/lifelog.py scan --home "$STORE" --inbox "$DEMO/Phone"
python3 -I -B Core/lifelog.py scan --home "$STORE" --inbox "$DEMO/Phone"
python3 -I -B Core/lifelog.py audit --home "$STORE"
python3 -I -B Core/lifelog.py daily --home "$STORE" --day 2025-01-15
```

Expect ten new events on the first scan and zero on replay. The last command prints the directory containing the offline HTML report, Markdown, JSONL, sessions and copies of referenced files.

</details>

## Build the Mac app

Use macOS 13 or later, Apple Command Line Tools with Swift 5.9 or newer, and a working `/usr/bin/python3` 3.9+ with SQLite 3.24 or newer. No pip packages are required. To use phone events, configure your own [file-producing shortcuts](FORMAT.md).

```sh
zsh Start.command --diagnose
zsh Start.command --build-only
open build/LifeLog.app
```

The script runs tests, builds and ad-hoc signs a local app, then checks it in an isolated temporary directory. It is not a notarized distribution. Review the code before building. Do not disable system protections. To remove it, quit from the menu bar and remove the build directory. Data is kept separately.

## First run and upgrades

Create a passphrase with at least 12 characters and keep it safe. There is no password recovery. The Mac app stores records inside an AES-256 encrypted, growing APFS disk image under `~/Library/Application Support/LifeLog Local Vault/` with a 32 GiB capacity. **Upgrading from 0.2.0 creates a fresh vault.** Your older plaintext directory at `~/Library/Application Support/LifeLog Local/` remains unchanged. Back it up separately.

1. Choose a dedicated inbox under **收件箱**. The app reads the top level and leaves originals in place. New images, audio, shares and notifications go to review by default. Review rules can miss secrets. Use synthetic events first.
2. Open **采集设置** to enable foreground app tracking and on-demand Apple Vision OCR separately. Exclusions affect Mac tracking only. The app estimates foreground time from paired events and shows dates in UTC+8. Audio transcription has no active engine. Trade history uses a normalized [offline CSV](FORMAT.md) only.
3. Pause collection or retry quarantined batches from the app. Audit stored copies by digest and recheck the inbox to repair from matching originals. Media checks cannot establish that every frame will decode. An abrupt exit can lose events still in memory.
4. Open **资料库** to run the isolated self-check, create an encrypted backup and copy it to a separate secure drive. Restore only trusted snapshots to a new directory. Check the restored data before relying on a backup.

## Privacy boundaries

Use the menu bar command **退出并锁定 LifeLog Local** and verify that the volume detaches. Closing a window, sleep or a forced quit can leave the vault accessible. Inbox originals, preferences such as folder paths, and files copied out of the volume remain outside its protection. Cloud folders may sync independently. Exports include the entire selected day even while search filters are active.

The CLI example above uses a **plaintext** temporary store. Add `--review-media` to `scan` to enable the extra intake review. Never point sample commands at a real vault. Real-device sync delays, sleep, permissions and sustained resource use still need manual testing.

[MIT license](LICENSE)
