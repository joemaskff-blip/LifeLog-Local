# Contributing

Use invented data for every report and test. Never attach a real screenshot, database, full path, account identifier or exported day to an issue. If a bug involves a private event, create a small synthetic example first.

Run these checks from the project root. The Python suite uses the standard library. Node is needed only to test the offline report filters.

```sh
python3 -I -B -m unittest discover -s Tests -v
python3 -B Tests/replay.py
python3 -B Tests/mixed_day.py
node Tests/test_preview.js
```

The optional `python3 -B Tests/long_directory.py` benchmark creates 10,000 small files in a temporary directory. Report the OS and Python version with timing results. For Mac changes, run `zsh Start.command --build-only` and distinguish the isolated smoke test from a manual UI check.

Include the expected behavior, reproduction steps and test results in each pull request. Keep collection opt-in and never silently overwrite input files. Good regression cases include duplicate arrivals, interrupted writes and missing attachments.
