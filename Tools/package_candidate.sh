#!/bin/bash
# Build-only; never invoked by the app or on a user's machine.
set -euo pipefail
umask 077
[[ $# = 1 && $(uname -s) = Darwin && $(uname -m) = arm64 ]]
[[ "${GITHUB_SHA:-}" =~ ^[a-f0-9]{40}$ ]]
tools=$(cd "$(dirname "$0")" && pwd -P)
output=$(cd "$1" && pwd -P)
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/lifelog-dmg.XXXXXXXX")
# Use a disposable environment. The two pure-Python wheels never enter LifeLog.
for py in python3 /opt/homebrew/bin/python3 python3.13 python3.12 python3.11; do
    if "$py" -I -c 'import sys; sys.exit(sys.version_info < (3,11))' 2>/dev/null; then
        "$py" -I -m venv "$work/venv"
        break
    fi
done
python="$work/venv/bin/python"
"$python" -I -m pip --isolated install --no-deps --only-binary=:all: --require-hashes \
    --disable-pip-version-check --index-url https://pypi.org/simple -r "$tools/dmg-layout.requirements"
swiftc -swift-version 5 "$tools/InstallArtwork.swift" -o "$work/artwork" -framework AppKit
"$python" -IB "$tools/package_candidate.py" "$tools/../Mac/LifeLog.app" "$output" "$work"
(cd "$output" && /usr/bin/shasum -a 256 -c SHA256SUMS)
