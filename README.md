# Exploration → Minecraft Bedrock converter

Converts Exploration `EXPS` saves (`saveNN.dat`) into `.mcworld` files.

## Installation

**App (Windows, Android):** see "Building the app" below. No Python, Node.js or compiler is needed to
*use* the finished app.

**From source:** only Python 3.9+ is needed. Pillow is optional (world icon).

    # Windows / Linux / macOS
    pip install pillow

    # Android (Termux)
    pkg install python python-pillow

A C++ compiler is needed only for `--fill-unvisited` when no prebuilt helper is present
(`pkg install clang` in Termux, `g++` on Linux, MinGW-w64 on Windows).
For the GUI also run `pip install kivy` and start `python main.py`.

## Usage

    python tools/export_bedrock_old.py save00.dat -o export --name MyWorld

On Windows: `python tools\export_bedrock_old.py "C:\Games\save00.dat" -o "C:\Exports"`.

Keep `saveNN.dat-journal` and `saveNN.dds` next to the save if they exist.
Open the resulting `.mcworld` with Minecraft. When re-exporting, delete the previously
imported world first.

| Option | Meaning |
|---|---|
| `-o`, `--out DIR` | Output folder (default `export/`) |
| `--name NAME` | World name |
| `--y-offset N` | Vertical shift; automatic by default |
| `--generator 0/1/2` | Force Old / Infinite / Flat |
| `--fill-unvisited` | Generate chunks the game never stored (see below) |
| `--terraingen PATH` | Use a specific terrain helper (repeatable) |
| `--fill-radius N` | Chunks around stored ones to generate (default 8, 0 = whole world) |
| `--force-fill` | Generate even if the generator does not match the save |
| `--stability` | End rods → light blocks, birch/dark oak pressure plates → carpets |
| `--swap-xz` | Mirror the horizontal axes |
| `--legacy` | Write old LegacyTerrain chunks (no vertical shift) |
| `--max-chunks N` | Stop after N chunks (for testing) |
| `--batch-chunks N` | LevelDB flush interval (default 40; lower uses less memory) |

## Features

**Reading saves**

- Chunk lookup through the save's B+tree index, with a page scan if it is damaged.
- Applies a leftover journal in memory (Kiloblocks `KBJ1` format). Your files are not modified.
- LZ4 chunk decompression, header data (terrain type, seed, time, player).

**World conversion**

- Blocks mapped by `blocks.txt`, including block states (doors, gates, trapdoors, stairs,
  slabs, torches, ladders and others).
- Water and lava, including water inside solid blocks.
- Ice becomes packed ice.
- Earth and Shore → Infinite world, shifted so both sea levels match, with deepslate below.
- Flat and Test → Flat world with a matching ground height.
- Player position, rotation and flying state, spawn point, time of day, seed.
- World icon from the save screenshot.
- Creative mode with cheats enabled, mob spawning off.
- Streaming export for large worlds, written with a built-in pure-Python LevelDB and NBT writer.
- Progress reporting and cancel hooks (`export_world(progress=..., cancel=...)`) used by the GUI.

## Unvisited chunks (optional)

The game stores only visited chunks. To generate the others:

    python tools/export_bedrock_old.py save00.dat --fill-unvisited

This needs a C++ compiler (`clang` in Termux, `g++` on Linux, MinGW-w64 on Windows,
Xcode command line tools on macOS). The bundled Kilopenblocks generator is built on first use.
To add the Kiloblocks generator as a second choice, build it from its sources:

    python tools/build_terraingen.py path/to/kiloblocks-main

Each generator is compared with the stored chunks. The best one is used, if it matches the
ground height matches in at least 80% of columns (median). The other takes over if it crashes. Slopes in generated
trees become leaves or are removed.

## Building the app (first release)

`main.py` + `app/main.py` is a Kivy front-end over the same converter. It has a file picker, world
name, the main options, a progress bar with cancel and a log. Build recipes are included but
**have not been run yet**:

- Windows: `pyinstaller exps2bedrock.spec` (after `python tools/build_terraingen.py`), see `.github/workflows/build.yml`.
- Android: `buildozer android debug` (CI installs the SDK build-tools first; see the workflow). Unvisited-chunk generation is not available there yet.
  Android 11+ may block reading saves outside the app's own folders; if the picker cannot see
  your save, copy it to Downloads.

On Windows the app uses ANGLE (OpenGL ES over Direct3D), so it also starts on virtual machines and
remote desktops that only report OpenGL 1.1.

## Other tools

| Command | Purpose |
|---|---|
| `python tools/exps_reader.py save00.dat` | Inspect a save |
| `python tools/world_ir.py --help` | Dump the save as an intermediate representation |
| `python tools/diag_bedrock_axes.py` | Developer test world for checking axis orientation (needs `plyvel`) |
| `tests/oracle/` | Node.js scripts that read a written database back with an independent LevelDB implementation |

## Limitations

- Only the overworld; no mobs or inventory.
- Unvisited areas are Minecraft's own terrain unless you use `--fill-unvisited`.
- Blocks without a Bedrock equivalent are approximated.

More: `docs/converter/` and `docs/exploration_save_format/`.

## Credits

`tools/terraingen/kilopenblocks/` comes from Kilopenblocks, © 2026 Kotofey008, Apache License 2.0
(see `LICENSE.md` in that folder).
