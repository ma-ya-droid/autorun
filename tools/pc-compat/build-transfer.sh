#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
id="$1"
[[ "$id" =~ ^[0-9a-f]{16}$ ]]
dest="$PWD/out/device/$id/transfer"
docker run --rm --network none --pull=never -v "$PWD/transfer.c:/transfer.c:ro" \
    -v "$dest:/out" "$(cat ../../horizon-wine/switch-dev.txt)" sh -ec '
    cd /tmp
    nx="$DEVKITPRO/libnx"
    port="$DEVKITPRO/portlibs/switch"
    aarch64-none-elf-gcc -O2 -Wall -Wextra -Werror -D__SWITCH__ -march=armv8-a+crc+crypto \
        -mtune=cortex-a57 -mtp=soft -fPIE -I"$nx/include" -I"$port/include" -I/out \
        -specs="$nx/switch.specs" /transfer.c -o relay.elf -L"$port/lib" -L"$nx/lib" -lz -lnx
    nacptool --create "Autorun test transfer" "Autorun Lab" "1.0" relay.nacp
    elf2nro relay.elf /out/relay.nro --nacp=relay.nacp --icon="$nx/default_icon.jpg"
    '
(cd "$dest" && sha256sum relay.nro > SHA256SUMS)
