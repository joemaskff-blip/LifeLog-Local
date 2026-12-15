#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
root="$HOME/Library/Application Support/LifeLogModels"
target="$root/BGE-zh-small-1"
if [[ -e "$target" || -L "$target" ]]; then echo "Existing BGE directory preserved."; exit 0; fi
mkdir -p "$root"
(cd runtime && bash fetch.sh)
bash build-model.sh
stage=$(mktemp -d "$root/.BGE.XXXXXX")
cp -R SearchModel "$stage/BGE"
mv -n "$stage/BGE" "$target"
test -x "$target/Embed"
