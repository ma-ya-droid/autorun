#!/bin/bash
# Use the native Linux filesystem for the long build. Windows remains authoritative.
set -euo pipefail
cd "$(dirname "$0")/../.."
work="$HOME/autorun-build"
out="$PWD/tools/pc-compat/out/build"
export WINE_NX_DEVICE_LAB=OFF
case "${1:-}" in
    lab) out="$out/lab"; export WINE_NX_DEVICE_LAB=ON ;;
    "") ;;
    *) echo 'Usage: build [lab]' >&2; exit 2 ;;
esac
if [ ! -d "$work/.git" ] || [ ! -x "$HOME/.cache/autorun/llvm-mingw/bin/llvm-readobj" ]; then
    echo 'The native AutorunDev build cache is missing. See README.md.' >&2
    exit 2
fi
if [ -n "$(git.exe status --porcelain --untracked-files=normal)" ]; then
    echo 'This builds a committed revision. Save your changes on the test branch first.' >&2
    exit 2
fi
commit=$(git.exe rev-parse HEAD)
if [ -n "$(git -C "$work" status --porcelain)" ]; then
    echo "Local changes in $work. Stopping before updating the build cache." >&2
    exit 2
fi
for repo in game-fixes horizon-dlls; do
    if [ "$(git.exe rev-parse "HEAD:$repo")" != "$(git -C "$work" rev-parse "HEAD:$repo")" ]; then
        echo "The $repo revision changed. Refresh that submodule in the native build cache." >&2
        exit 2
    fi
done
if ! git -C "$work" cat-file -e "$commit^{commit}" 2>/dev/null; then
    bundle=$(mktemp)
    trap 'rm -f "$bundle"' EXIT
    old=$(git -C "$work" rev-parse HEAD)
    if git.exe merge-base --is-ancestor "$old" HEAD; then
        git.exe bundle create - HEAD "^$old" > "$bundle"
    else
        git.exe bundle create - HEAD > "$bundle"
    fi
    # The submodules here are exported snapshots, checked against the pins above.
    git -C "$work" fetch -q --no-recurse-submodules --no-tags "$bundle" HEAD
fi
cd "$work"
git -c advice.detachedHead=false checkout -q --detach "$commit"
export WINE_NX_LLVM_MINGW="$HOME/.cache/autorun/llvm-mingw" WINE_NX_JOBS=6
export WINE_NX_FEX=1 WINE_NX_DXVK=1 WINE_NX_VKD3D=1
mkdir -p "$out"
sh horizon-wine/build-amd64-components.sh > "$out/build.log" 2>&1 || {
    tail -40 "$out/build.log" >&2
    exit 1
}
src=horizon-wine/build-switch-amd64
python3 - "$src/wine-nx-runtime.nro" <<'PY'
import sys
with open(sys.argv[1],"rb") as f:
    f.seek(16)
    if f.read(4) != b"NRO0":
        raise SystemExit("Invalid NRO header")
PY
cp "$src/wine-nx-runtime.nro" "$out/"
if [ "$WINE_NX_DEVICE_LAB" = OFF ]; then
    cp "$src/wine-nx-amd64-box64-fex-mesa-dxvk-vkd3d.zip" "$out/normal.zip"
fi
printf '%s\n' "$commit" > "$out/revision.txt"
(cd "$out" && sha256sum wine-nx-runtime.nro | tee SHA256SUMS)
echo "$out/wine-nx-runtime.nro"
