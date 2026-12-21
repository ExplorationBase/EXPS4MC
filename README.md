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

## The app (Android and Windows)

`main.py` + `app/` is a Kivy front-end over the same converter, styled after Material 3 (it follows
the system light/dark mode, and uses Material You colours on Android 12+).

**Android.** Two ways to give the app a save:

- *Select files* / *Select folder* use the system file picker (Storage Access Framework). They work
  without any permission: the app only gets the files you pick. Choose `saveNN.dat`, optionally with
  `saveNN.dds` and `saveNN.dat-journal`, or the folder that contains them.
- *Scan storage for saves* reads files by path. It needs file access, so the app declares the storage
  permissions and asks for them when you first tap it ("All files access" on Android 11+).

When the conversion finishes, choose where to save the `.mcworld`, then tap *Open in Minecraft*.
No app can read `Android/data` (Android 11+ blocks it for pickers and for "All files access"),
so copy a save from there to another folder first.

**Windows.** Native file dialogs; the `.mcworld` goes to the output folder you choose.

**Building.** The package is `ir.explorationbase.EXPS4MC`. Build recipes are in
`.github/workflows/build.yml` (Windows: PyInstaller; Android: Buildozer).
The Android build is signed from these repository secrets:

| Secret | Meaning |
|---|---|
| `ANDROID_KEYSTORE_BASE64` | Your keystore file, base64 encoded (`base64 -w0 release.keystore`) |
| `ANDROID_KEYSTORE_PASSWORD` | Keystore password |
| `ANDROID_KEY_ALIAS` | Key alias |
| `ANDROID_KEY_PASSWORD` | Key password |

Without them, the APK is signed with the public test key in `android/testkey.p12`
(fine for testing, but every build installs over the previous one only with the same key).

The launcher icon is `@mipmap/ic_launcher` (`android_res/`: legacy, round and adaptive with
a monochrome layer for themed icons), made from the project's SVG.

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
