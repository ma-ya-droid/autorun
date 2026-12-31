#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out/probe
docker run --rm --network none --pull=never -v "$PWD/probe.c:/probe.c:ro" \
    -v "$PWD/out/probe:/out" "$(cat ../../horizon-wine/switch-dev.txt)" sh -ec '
    cd /tmp
    nx="$DEVKITPRO/libnx"
    aarch64-none-elf-gcc -O2 -Wall -Wextra -Werror -D__SWITCH__ -march=armv8-a+crc+crypto \
        -mtune=cortex-a57 -mtp=soft -fPIE -I"$nx/include" -specs="$nx/switch.specs" \
        /probe.c -o probe.elf -L"$nx/lib" -lnx
    nacptool --create "Autorun hardware check" "Autorun Lab" "1.0" probe.nacp
    elf2nro probe.elf /out/probe.nro --nacp=probe.nacp --icon="$nx/default_icon.jpg"
    '
(cd out/probe && sha256sum probe.nro > SHA256SUMS)
