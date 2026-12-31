#!/bin/bash
# Build the local paired foreground app independently of the runtime.
set -euo pipefail
cd "$(dirname "$0")"
dest="$PWD/out/usb"
py=out/usb/venv/Scripts/python.exe
if [ ! -f "$py" ]; then py.exe -3 -m venv out/usb/venv; fi
if ! "$py" -c 'import importlib.metadata as m; assert m.version("pyusb") == "1.3.1" and m.version("libusb-package") == "1.0.30.1"' 2>/dev/null; then
    "$py" -m pip --disable-pip-version-check install --only-binary=:all: pyusb==1.3.1 libusb-package==1.0.30.1
fi
"$py" -c 'import libusb_package; assert libusb_package.get_libusb1_backend() is not None'
"$py" usb_lab.py header
docker run --rm --network none --pull=never \
    -v "$PWD/usb_lab.c:/src/usb_lab.c:ro" -v "$PWD/usb_switch.h:/src/usb_switch.h:ro" \
    -v "$PWD/usb_install.h:/src/usb_install.h:ro" \
    -v "$dest:/out" "$(cat ../../horizon-wine/switch-dev.txt)" sh -ec '
    cd /tmp
    nx="$DEVKITPRO/libnx"
    port="$DEVKITPRO/portlibs/switch"
    aarch64-none-elf-gcc -O2 -Wall -Wextra -Werror -D__SWITCH__ -march=armv8-a+crc+crypto \
        -mtune=cortex-a57 -mtp=soft -fPIE -I"$nx/include" -I"$port/include" -I/out \
        -specs="$nx/switch.specs" /src/usb_lab.c -o usb.elf -L"$port/lib" -L"$nx/lib" -lz -lnx
    nacptool --create "Autorun USB Lab" "Autorun Lab" "1.0" usb.nacp
    elf2nro usb.elf /out/autorun-usb.nro --nacp=usb.nacp --icon="$nx/default_icon.jpg"
    '
(cd "$dest" && sha256sum autorun-usb.nro | tee SHA256SUMS)
echo "Local paired receiver: $dest/autorun-usb.nro (do not distribute)"
