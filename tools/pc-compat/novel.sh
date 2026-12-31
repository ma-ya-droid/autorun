#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out="$PWD/out/novel/$(date +%Y%m%d-%H%M%S-%N)"
mkdir -p "$out"
echo "$out"
name="autorun-novel-$$"
trap 'docker stop -t 2 "$name" >/dev/null 2>&1 || true' EXIT
timeout 140 docker run --rm --init --pull=never --network none --name "$name" \
    --cap-drop ALL --security-opt no-new-privileges --memory 3g --pids-limit 384 --cpus 3 \
    -v "$HOME/pc-games/renpy-8.6.2-sdk:/game:ro" -v "$PWD/novel.py:/lab.py:ro" -v "$out:/out" \
    --entrypoint xvfb-run autorun-pc:local -a -s "-screen 0 1280x720x24 -nolisten tcp" \
    python3 /lab.py 2>"$out/wine.log"
