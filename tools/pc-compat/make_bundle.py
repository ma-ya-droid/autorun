"""Build an offline bundle from pinned local files. No filenames come over the wire."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import zlib
import zipfile

from device_io import ROOT, GAMES, NRO, load_run, locations, sha, endpoint

OUT = ROOT.parent
BUNDLE = OUT / "probe/bundle"
DLLS = Path.home() / "autorun-build/horizon-dlls/switch/wine"


def validate(name):
    path = PurePosixPath(name)
    if (not name.isascii() or len(name) > 240 or str(path) != name or path.is_absolute()
            or ".." in path.parts or any(c in name for c in '"\\:\0\r\n') or not path.parts):
        raise ValueError(f"Unsupported path: {name!r}")


def encode(item):
    name, obj, expected = item
    validate(name)
    data = obj if isinstance(obj, bytes) else obj.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected and digest != expected:
        raise ValueError("Contents differ from manifest: " + name)
    packed = zlib.compress(data, 3)
    return (name, len(data), len(packed), digest), packed


def write_bundle(base, items):
    with ThreadPoolExecutor(max_workers=4) as pool, base.with_suffix(".bin").open("wb") as dst:
        entries = []
        for entry, packed in pool.map(encode, items):
            dst.write(packed)
            entries.append(entry)
    base.with_suffix(".json").write_text(json.dumps(entries))
    print(base.name, len(entries), "files,", sum(e[1] for e in entries), "bytes,",
          base.with_suffix(".bin").stat().st_size, "packed", flush=True)
    return entries


def common():
    files = []
    manifest = DLLS / "horizon-dlls/manifest.json"
    repo = Path.home() / "autorun-build"
    if subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD:horizon-dlls"]).strip() != \
            subprocess.check_output(["git.exe", "rev-parse", "HEAD:horizon-dlls"]).strip():
        raise ValueError("Mismatched DLL snapshot")
    for f in json.loads(manifest.read_text())["files"]:
        name = f["path"] + "/" + f["name"]
        validate(name)
        files.append(("fresh/" + name, DLLS / name, f["sha256"]))
    for f in (manifest, manifest.with_name("classes.reg")):
        files.append(("fresh/horizon-dlls/" + f.name, f, sha(f)))
    with zipfile.ZipFile(OUT / "build/normal.zip") as archive:
        official = json.loads(archive.read("switch/wine/build-manifest.json"))["files"]
        if official["wine-nx-runtime.nro"] != sha(OUT / "build/wine-nx-runtime.nro"):
            raise ValueError("Runtime package mismatch")
        for info in archive.infolist():
            if info.is_dir():
                continue
            if not info.filename.startswith("switch/wine/"):
                raise ValueError("Unexpected file in runtime package")
            name = info.filename[len("switch/wine/"):]
            if name not in official and name != "build-manifest.json":
                raise ValueError(name)
            files.append(("fresh/" + name, archive.read(info), official.get(name)))
    write_bundle(BUNDLE / "common", files)


def session(token, host, fresh, retry_setup=False, box64=False):
    base, meta = load_run(token)
    app, data = locations(token)
    if endpoint(host)[0] != host:
        raise ValueError("Expected LAN IPv4 without port")
    if meta["game"] not in GAMES or sha(OUT / "build/lab/wine-nx-runtime.nro") != meta["files"][f"{app}/{NRO}"]:
        raise ValueError("Prepare a new session for this build")
    files = []
    for rel, digest in meta["files"].items():
        if rel.startswith(app + "/"):
            name = rel[len(app)+1:]
            if name not in ("request.txt", NRO):
                raise ValueError(name)
        elif rel.startswith(data + "/"):
            name = ("fresh/drive_c/autorun-lab-" + token + "/" if fresh else "game/") + rel[len(data)+1:]
        else:
            raise ValueError(rel)
        files.append((name, base / "sd" / rel, digest))
    if box64:
        files.append(("box64.txt", b"1\n", None))
    if fresh or retry_setup:
        ticket = base / "sd" / app / "request.txt"
        files.append(("setup-request.txt", ticket, sha(ticket)))
    entries = json.loads((BUNDLE / "common.json").read_text()) if fresh else []
    dest = base / "transfer"
    dest.mkdir(exist_ok=True)
    entries.extend(write_bundle(dest / "session", files))
    seen = set()
    with (dest / "manifest.h").open("w", encoding="ascii") as h:
        h.write(f'#define RUN_ID "{token}"\n#define PC_IP "{host}"\n#define FRESH {int(fresh)}\n')
        h.write(f'#define RETRY_SETUP {int(retry_setup)}\n')
        h.write(f'#define BYTES_REQUIRED {sum(e[1] for e in entries)}ULL\n')
        h.write("static const struct entry entries[] = {\n")
        for rel, size, packed, digest in entries:
            validate(rel)
            if rel.casefold() in seen or size > 64 * 1024**2 or packed > 64 * 1024**2:
                raise ValueError(rel)
            seen.add(rel.casefold())
            check = ",".join(str(n) for n in bytes.fromhex(digest))
            h.write(f'{{"{rel}", {size}, {packed}, {{{check}}}}},\n')
        h.write("};\n")
    (dest / "info.json").write_text(json.dumps(dict(id=token, pc=host, fresh=fresh,
                                                   files=len(entries), total=sum(e[2] for e in entries))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--common", action="store_true")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--retry-setup", action="store_true")
    parser.add_argument("--box64", action="store_true")
    parser.add_argument("--session")
    parser.add_argument("--pc")
    args = parser.parse_args()
    BUNDLE.mkdir(parents=True, exist_ok=True)
    if args.common:
        common()
    if args.session:
        session(args.session, args.pc, args.fresh, args.retry_setup, args.box64)
