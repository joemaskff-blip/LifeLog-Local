# Inbox and storage contract

Use one file per event in a dedicated, flat directory. Store all dates in filenames as UTC+8 local time with three millisecond digits. The worker waits at least a second after the last write and retries recognized placeholders. This reduces partial reads but cannot prove cloud sync has finished.

| Example filename | Example contents |
| --- | --- |
| `open_20250115_081205_020.txt` | `Reader \|打开\|2025-01-15 08:12:05.020` |
| `close_20250115_082411_114.txt` | `Reader \|关闭\|2025-01-15 08:24:11.114` |
| `share_20250115_101310_024.txt` | `https://example.org/reading` or plain text |
| `notify_20250115_111213_120.txt` | `Inbox \|通知触发\|2025-01-15 11:12:13.120` |
| `voice_20250115_151000_001.m4a` | M4A audio, no transcription |
| `IMG_0001.png` | Image bytes. Other recognized extensions include jpg, jpeg, webp, heic and heif. |

Text uses UTF-8. The parser splits the final two vertical bars, so a name may contain a bar. Notification triggers do not prove that a message was read. Body times take precedence for app events. Missing offsets default to UTC+8. The source filename and source time are retained separately from receipt time.

A phone event gets a receipt after its bytes have been verified. A duplicate timestamped file with a supported numeric copy suffix can reuse an existing event. Two image names may represent distinct events even when their bytes match. Attachment storage uses a digest and file extension. Sessions are paired by device and app, split at midnight, and merged for overall coverage. Ambiguous revisions interrupt pairing.

## Maintenance commands

Use the temporary store from the [offline demo](docs/history/0.5.en.md#try-the-demo). Keep CLI experiments separate from the Mac vault. CLI databases, exports and ordinary snapshots are plaintext. Repeat the audit command while the result contains `"active": true`.

```sh
python3 -I -B Core/lifelog.py receipts --home "$STORE" --limit 25
python3 -I -B Core/lifelog.py audit --home "$STORE" --limit 32
SNAP="$(python3 -I -B Core/lifelog.py backup --home "$STORE" | python3 -c 'import json,sys; print(json.load(sys.stdin)["output"])')"
DEST="$(mktemp -d)"
python3 -I -B Core/lifelog.py restore --snapshot "$SNAP" --home "$DEST/Restored"
```

Restoration refuses existing destinations, incomplete snapshots, invalid database hashes and corrupt objects. Checksums detect accidental damage. They do not authenticate a backup's origin. A snapshot excludes the original inbox, preferences, prior exports and unsaved events.

## Offline trade history example

Use a new temporary store for this synthetic CSV. Each timestamp has an explicit offset. Use an alias unrelated to an account number. The range starts at midnight and excludes the following midnight.

```sh
STORE="$(mktemp -d)"
python3 -I -B Core/lifelog.py mt5-import --home "$STORE" --csv examples/MT5/Deals.csv --source demo --start 2025-01-14T00:00:00+08:00 --end 2025-01-15T00:00:00+08:00 --offset-basis broker_statement --complete-history
python3 -I -B Core/lifelog.py mt5-day --home "$STORE" --day 2025-01-14
```

Expect two simulated deals. Declare complete history only for an interval fully covered by the export. Partial evidence leaves the daily total unknown. Observing a foreground trading app alone cannot establish a deal. No terminal connection or credentials are used.
