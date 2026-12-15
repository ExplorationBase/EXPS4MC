#!/usr/bin/env python3
"""
Build the terrain helpers. Needs g++ or clang++ (MinGW-w64 on Windows).

  python tools/build_terraingen.py                        # bundled Kilopenblocks generator
  python tools/build_terraingen.py path/to/kiloblocks-main  # also the Kiloblocks one
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent / "terraingen"
EXT = ".exe" if sys.platform == "win32" else ""
BUNDLED = HERE / f"terraingen-kilopenblocks{EXT}"
EXTERNAL = HERE / f"terraingen-kiloblocks{EXT}"


def _compile(out: Path, flags: list[str], sources: list[Path]) -> None:
    cxx = shutil.which("g++") or shutil.which("clang++")
    if not cxx:
        sys.exit("No C++ compiler found (Termux: pkg install clang)")
    cmd = [cxx, "-std=c++17", "-O2", "-ffp-contract=off", *flags,
           str(HERE / "terraingen.cpp"), *map(str, sources), "-o", str(out)]
    if sys.platform == "win32":
        cmd.append("-static")
    subprocess.check_call(cmd)
    print(f"Built {out}")


def build_bundled() -> None:
    src = HERE / "kilopenblocks"
    _compile(BUNDLED, ["-I", str(src)], [src / "TerrainGenerator.cpp", src / "Noise.cpp"])


def build_kiloblocks(tree: Path) -> None:
    src = tree / "src"
    if not (src / "game" / "Terrain.cpp").is_file():
        sys.exit(f"{src / 'game' / 'Terrain.cpp'} not found")
    _compile(EXTERNAL,
             ["-DUSE_KILOBLOCKS", "-I", str(src), "-idirafter", str(HERE / "stub")],
             [src / "game" / "Terrain.cpp", src / "game" / "Noise.cpp"])


def helpers(build: bool = True) -> list[Path]:
    """Built helpers; builds the bundled one if missing and a compiler exists."""
    if build and not BUNDLED.is_file() and not getattr(sys, "frozen", False):
        try:
            build_bundled()
        except (SystemExit, subprocess.CalledProcessError, OSError) as e:
            print(f"Terrain helper not built: {e}")
    return [p for p in (BUNDLED, EXTERNAL) if p.is_file()]


def main() -> None:
    build_bundled()
    if len(sys.argv) > 1:
        build_kiloblocks(Path(sys.argv[1].strip('"')))


if __name__ == "__main__":
    main()
