#!/usr/bin/env bash
# Stage only public worker sources and synthetic tests. Never open an installed vault.
set -euo pipefail
umask 077
root="$(cd "$(dirname "$0")/.." && pwd -P)"
stage="$(mktemp -d "${TMPDIR:-/tmp}/lifelog-acceptance.XXXXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
# mktemp can return /var or /tmp on macOS. Use the physical name of
# this directory we just created before passing paths to the strict gate.
stage="$(cd "$stage" && pwd -P)"
resource="$stage/Mac/LifeLog.app/Contents/Resources"
mkdir -p "$resource" "$stage/home" "$stage/tmp" "$stage/Mac/Source/Sources" "$stage/examples" "$stage/Mac/Assets" "$stage/Tools"
cp "$root/examples/Phone-synthetic-tone.m4a" "$stage/examples/"
cp "$root/Mac/Source/Sources/Smoke.swift" "$stage/Mac/Source/Sources/"
cp "$root"/Mac/WorkerSource/*.py "$root"/Mac/WorkerSource/timeline.html "$resource/"
cp "$root"/Mac/Assets/Check.png "$resource/Check.png"
cp "$root"/Mac/Assets/Check.png "$stage/Mac/Assets/"
cp "$root"/Mac/test*.py "$root"/Mac/bench_cp40_r2_selection.py "$stage/Mac/"
for support in external_read.py external_analysis_package.py verify_synthetic_restore.py local_vault_read.py local_typed_views.py cp13_tunnel_bridge.py notion_projection_sync.py; do
  if [ -f "$root/Tools/$support" ]; then cp "$root/Tools/$support" "$stage/Tools/"; fi
done
ln -s "$resource" "$stage/Mac/WorkerSource"
python="$(command -v python3)"
export HOME="$stage/home" TMPDIR="$stage/tmp" XDG_CACHE_HOME="$stage/home/.cache"
unset PYTHONPATH PYTHONHOME
cd "$stage/Mac"
if [ "$#" -eq 0 ]; then
  # These cases do not require model weights, Mac frameworks or Apple hardware.
  set -- test060 test061 test070.CenterTest.test_web test070.CenterTest.test_empty \
    test080 test090 test110 \
    test120.ChatTest.test_grounding test120.ChatTest.test_follow \
    test120.ChatTest.test_history test120.ChatTest.test_intents test120.ChatTest.test_malformed \
    test120.ChatTest.test_chinese_project test120.ChatTest.test_clipped \
    test120.ChatTest.test_no_ocr test120.ChatTest.test_reference_followup test120.ChatTest.test_resume_index
  for test in test013*.py test140*.py test141*.py test150*.py test160*.py test170*.py test180*.py test19*.py test20*.py test21*.py test22*.py test23*.py test24*.py test25*.py test27*.py test28*.py test29*.py test30*.py test31*.py test32*.py test33*.py test34*.py test35*.py test36*.py test37*.py test38*.py test39*.py test40*.py; do
    if [ -f "$test" ]; then set -- "$@" "${test%.py}"; fi
  done
fi
"$python" -B -m unittest -v "$@"
