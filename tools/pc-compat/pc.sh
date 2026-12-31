#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-all}" in
    bootstrap)
        docker build -t autorun-pc:local .
        python3 fetch_games.py
        python3 run.py scan
        ;;
    doctor)
        git --version
        clang --version | head -1
        python3 --version
        docker version --format 'Docker {{.Server.Version}}'
        docker image inspect autorun-pc:local --format 'Wine image {{.Id}}'
        docker image inspect "$(cat ../../horizon-wine/switch-dev.txt)" --format 'Switch image {{.Id}}'
        test -f ../../horizon-wine/vendor/box64/LICENSE
        test -r ../../horizon-dlls/switch/wine/horizon-dlls/manifest.json
        test -r ../../game-fixes/switch/wine/game-fixes/index.json
        python3 -m unittest -v test_runner test_device test_usb
        python3 run.py scan
        ;;
    device)
        shift
        if [ "${1:-}" = probe ]; then
            bash build-probe.sh
            py.exe -3 probe.py "${2:?Specify Switch IPv4 address}"
            exit
        fi
        python3 device.py "$@"
        ;;
    novel)
        bash novel.sh
        ;;
    build)
        shift
        if [ "${1:-}" = usb ]; then exec bash build-usb.sh; fi
        bash build-runtime.sh "$@"
        ;;
    baseline)
        python3 baseline.py "${2:?Specify the reviewed results.json}"
        ;;
    compare)
        shift
        python3 run.py all --baseline out/baseline.json "$@"
        ;;
    *) python3 run.py "$@" ;;
esac
