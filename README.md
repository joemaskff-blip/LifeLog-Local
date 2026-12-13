# LifeLog Local

[简体中文](README.zh-CN.md) · [Data format](FORMAT.md) · [Contributing](CONTRIBUTING.md)

LifeLog Local turns small event files into a searchable timeline on your Mac. It works offline and needs no account, AI service or background server. A SwiftUI menu bar app runs a Python worker on demand. The current interface and daily reports are in Simplified Chinese.

**Source preview · 0.2.0.** This is an early project. Try the synthetic demo first. A successful build checks the packaged worker with temporary data. It does not test your iCloud setup, app tracking or OCR accuracy.

## Try a day in a temporary folder

Run from a checkout using Python 3.9 or newer. The demo generator creates a new temporary directory with synthetic events and prints its path. Open `Timeline.html` inside it to see the combined example. The commands below import only its ten phone files into a separate temporary database.

```sh
DEMO="$(python3 -B Tests/make_demo.py)"
STORE="$(mktemp -d)"
python3 -I -B Core/lifelog.py scan --home "$STORE" --inbox "$DEMO/Phone"
python3 -I -B Core/lifelog.py scan --home "$STORE" --inbox "$DEMO/Phone"
python3 -I -B Core/lifelog.py audit --home "$STORE"
python3 -I -B Core/lifelog.py daily --home "$STORE" --day 2025-01-15
```

Expect ten new events on the first scan and zero on replay. The last command prints the directory containing the offline HTML report, Markdown, JSONL, sessions and copies of referenced files.

## Build the Mac app

Use macOS 13 or later, Apple Command Line Tools with Swift 5.9 or newer, and a working `/usr/bin/python3` with SQLite. No pip packages are required.

```sh
zsh Start.command --diagnose
zsh Start.command --build-only
open build/LifeLog.app
```

The script runs tests, builds and ad-hoc signs a local app, then checks it in an isolated temporary directory. It is not a notarized distribution. Review the code before building. Do not disable system protections. To remove it, quit from the menu bar and remove the build directory. Data is kept separately.

## What it records

- Select a dedicated inbox. LifeLog reads the top level, keeps originals in place and stores verified copies by SHA-256. Files can arrive late or in a different order.
- Turn on foreground application logging only if desired. Excluded app names affect Mac tracking. They do not redact phone screenshots.
- Write a note or run Apple Vision on a selected image. Search for multiple terms separated by spaces. Dates are displayed in UTC+8.
- Check missing or damaged originals with a resumable audit. Recheck the source folder to repair copies if the matching original still exists. A changed file with the same name is kept for review.
- Make a snapshot and test restoration in a fresh directory. The application never silently replaces the active store.

## Privacy and limits

Data lives in `~/Library/Application Support/LifeLog Local/`. Keep this directory outside Git and any synced folder. The database, attachments, exports and snapshots have **no application-level encryption**. A synced inbox may send files to your storage provider. Never use a whole photo library, personal cloud root or chat archive as the inbox. Daily exports include the entire selected day, even when search is active.

Foreground time is an estimate. Unpaired events stay uncertain. An image's modification time can differ from its capture time. A crash can lose Mac events still in the in-memory batch. Media checks verify headers and bytes, not complete decoding. Keep an independent backup. Only restore snapshots you trust.

[MIT license](LICENSE)
