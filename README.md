# LifeLog Local

[简体中文](README.zh-CN.md) · [Data format](FORMAT.md) · [Contributing](CONTRIBUTING.md)

LifeLog Local turns small event files into a searchable timeline on your Mac. It works offline and needs no account, AI service or background server. A SwiftUI menu bar app runs a Python worker on demand. The current interface and daily reports are in Simplified Chinese.

**Source preview · 0.4.0.** This preview adds an encrypted Mac vault, review before import, queue recovery, and offline trade history import. Try the synthetic demo first. A successful build checks the packaged worker with temporary data. It does not test your iCloud setup, app tracking or OCR accuracy.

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

Use macOS 13 or later, Apple Command Line Tools with Swift 5.9 or newer, and a working `/usr/bin/python3` 3.9+ with SQLite 3.24 or newer. No pip packages are required.

```sh
zsh Start.command --diagnose
zsh Start.command --build-only
open build/LifeLog.app
```

The script runs tests, builds and ad-hoc signs a local app, then checks it in an isolated temporary directory. It is not a notarized distribution. Review the code before building. Do not disable system protections. To remove it, quit from the menu bar and remove the build directory. Data is kept separately.

## First run and upgrades

Create a passphrase with at least 12 characters and keep it safe. There is no password recovery. The Mac app stores records inside an AES-256 encrypted, growing APFS disk image under `~/Library/Application Support/LifeLog Local Vault/` with a 32 GiB capacity. **Upgrading from 0.2.0 creates a fresh vault.** Your older plaintext directory at `~/Library/Application Support/LifeLog Local/` remains unchanged. Back it up separately.

1. Choose a dedicated inbox. The app reads the top level and leaves originals in place. New images, audio, shares and notifications go to review by default. Review rules can miss secrets. Use synthetic events first.
2. Enable foreground app tracking and on-demand Apple Vision OCR separately. Exclusions affect Mac tracking only. The app estimates foreground time from paired events and shows dates in UTC+8. Audio transcription has no active engine. Trade history uses a normalized [offline CSV](FORMAT.md) only.
3. Pause collection or retry quarantined batches from the app. Audit stored copies by digest and recheck the inbox to repair from matching originals. Media checks cannot establish that every frame will decode. An abrupt exit can lose events still in memory.
4. Create an encrypted backup and copy it to a separate secure drive. Restore only trusted snapshots to a new directory. Check the restored data before relying on a backup.

## Privacy boundaries

Use the menu bar command **退出并锁定 LifeLog Local** and verify that the volume detaches. Closing a window, sleep or a forced quit can leave the vault accessible. Inbox originals, preferences such as folder paths, and files copied out of the volume remain outside its protection. Cloud folders may sync independently. Exports include the entire selected day even while search filters are active.

The CLI example above uses a **plaintext** temporary store. Add `--review-media` to `scan` to enable the extra intake review. Never point sample commands at a real vault. Real-device sync delays, sleep, permissions and sustained resource use still need manual testing.

[MIT license](LICENSE)
