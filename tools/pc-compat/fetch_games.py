"""Fetch the three public demo packages from their authors. Never overwrite a game."""
import hashlib
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

SOURCES = [
    ("cave", "https://studiopixel.jp/binaries/dou_1006.zip",
     "68d0dfab0afa2bfb0c6f750638d6a8883576cbbe33f65be8ff51d74272d0eea0"),
    ("mines", "https://www.chiark.greenend.org.uk/~sgtatham/puzzles/mines.exe",
     "eac20763286674102292ce38fd65c95686072f334e3bc2a91f7dc37212654e0e"),
    ("renpy-8.6.2-sdk", "https://www.renpy.org/dl/8.6.2/renpy-8.6.2-sdk.zip",
     "a740bb9c3268ebf9d78ea5f121c63ea6bcdfd7bd4ff6e5b139b8a8dbc56b6e97"),
]


def verify(path, sha):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError(f"Unexpected SHA-256 for {path.name}. Review the publisher's version.")


def fetch(library, cache):
    library.mkdir(exist_ok=True, parents=True)
    cache.mkdir(exist_ok=True, parents=True)
    for game, url, sha in SOURCES:
        dest = library / game
        archive = cache / url.rsplit("/", 1)[-1]
        if dest.exists():
            print("Already installed:", dest)
            continue
        if not archive.exists():
            with TemporaryDirectory(dir=cache) as work:
                tmp = Path(work) / archive.name
                subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "2", "--max-time",
                                "600", "--max-filesize", "400000000", "-o", str(tmp), url], check=True)
                verify(tmp, sha)
                tmp.rename(archive)
        verify(archive, sha)
        with TemporaryDirectory(dir=library) as work:
            stage = Path(work) / "unpack"
            stage.mkdir()
            if archive.suffix == ".zip":
                with ZipFile(archive, metadata_encoding="cp932" if game == "cave" else None) as z:
                    if sum(f.file_size for f in z.infolist()) > 1_500_000_000:
                        raise ValueError("Unexpected archive size")
                    z.extractall(stage)
            else:
                shutil.copyfile(archive, stage / archive.name)
            (stage / game if game.startswith("renpy-") else stage).rename(dest)
        print("Installed:", dest)


if __name__ == "__main__":
    fetch(Path.home() / "pc-games", Path.home() / ".cache/autorun/downloads")
