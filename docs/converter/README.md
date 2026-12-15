# Exploration → Minecraft Bedrock World Converter

Converts Exploration (`saveNN.dat`, EXP1/EXPS container) worlds into Minecraft Bedrock Edition worlds (folder + `.mcworld`).

| Field | Value |
|-------|-------|
| **Status** | Production-usable for terrain, orientations, liquids, player pose |
| **Primary entry point** | `tools/export_bedrock_old.py` |
| **Input** | Exploration `*.dat` (EXP1 page store + EXPS GameHeader) |
| **Output** | Bedrock world folder + `.mcworld` zip |
| **Last major focus** | Streaming large Earth saves, dual-layer liquids, block-state mapping, Flat surface matching |

This documentation describes the **converter tooling only**. The original Exploration save format is documented separately in [`../exploration_save_format/`](../exploration_save_format/) and must not be re-derived here.

---

## Capabilities (implemented)

- Read EXP1 containers via page-chain scan (`ExpsReader`) without a full index tree.
- Map EXPS block IDs → Bedrock block names + states using `blocks.txt` + annotation parsing.
- Map EXPS per-cell `uint16` state bits → directions, slab halves, door/gate/trapdoor bits, liquid presence/level.
- Dual-layer SubChunk export for waterlogged / lavalogged solids (Bedrock secondary storage).
- Generator selection:
  - EXPS Earth (`terrain_type=2`) → Bedrock Infinite (`Generator=1`)
  - EXPS Flat / Test (`1` / `0`) → Bedrock Flat (`Generator=2`) with measured surface height → `FlatWorldLayers`
  - Optional force via `--generator 0|1|2` (0 = Old / LimitedWorld)
- Streaming export: chunks are processed and LevelDB is flushed in batches (default 40) so multi-thousand-chunk Earth saves fit in ~1 GB RAM.
- Player position and rotation from GameHeader floats → `level.dat` + `~local_player`.
- Optional classic LegacyTerrain (`--legacy`, tag `0x30`) for older clients.
- Optional axis mirror (`--swap-xz`).
- Optional stability remaps (`--stability`: end rod → light block, certain pressure plates → carpets). Ice is always remapped to packed ice.
- Produces `exps_export_meta.json` next to the world for diagnostics.

## Non-goals / not implemented

- Entities, inventory, chests contents (none persisted in examined Exploration saves).
- Full lighting (sky/block left for client recalculation).
- Biome variety (plains only).
- Complete official StorageFile index-tree walk (reader uses recovery page-chain scan).
- Java Edition export.
- Writing Exploration saves back.

See [LIMITATIONS.md](LIMITATIONS.md) for details and technical debt.

---

## Quick start

### Dependencies

- Python 3.10+ recommended
- `nbtlib` (`pip install nbtlib`)
- Node.js (for LevelDB writer)
- Local package: `tools/node_modules/@jsprismarine/leveldb` (already vendored in this repository)

No system-wide LevelDB install is required; the Node writer uses the vendored JS implementation.

### Convert a world

```bash
# From repository root (artifacts/)
python3 tools/export_bedrock_old.py save03.dat -o export --name EXPS_save03

# Large Earth world (streaming)
python3 tools/export_bedrock_old.py save45.dat -o export --name EXPS_save45

# Force Old / LimitedWorld
python3 tools/export_bedrock_old.py save00.dat -o export --generator 0

# Axis mirror if the map looks mirrored
python3 tools/export_bedrock_old.py save00.dat -o export --swap-xz

# Classic LegacyTerrain for maximum Old-client compatibility
python3 tools/export_bedrock_old.py save03.dat -o export --legacy --name EXPS_save03_legacy

# Stability remaps (end_rod → light_block_14, some plates → carpets)
python3 tools/export_bedrock_old.py save09.dat -o export --stability
```

Outputs:

- `export/<name>/` — Bedrock world folder (`level.dat`, `db/`, `levelname.txt`, `exps_export_meta.json`)
- `export/<name>.mcworld` — zip suitable for import

### Inspect an EXPS file (no export)

```bash
python3 tools/exps_reader.py save03.dat
python3 tools/exps_reader.py save03.dat --list-chunks
python3 tools/exps_reader.py save03.dat --dump-chunk 0 0
```

Optional full IR load (memory-heavy for large Earth saves):

```bash
python3 tools/world_ir.py save03.dat
```

---

## Documentation map

| Document | Contents |
|----------|----------|
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, data flow, module roles |
| [API.md](API.md) | Functions, classes, CLI |
| [ALGORITHMS.md](ALGORITHMS.md) | Indexing, state mapping, liquids, subchunk encoding, streaming |
| [FORMATS.md](FORMATS.md) | Input EXPS interaction, output Bedrock keys/tags, level.dat |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Build, run, debug, extend |
| [LIMITATIONS.md](LIMITATIONS.md) | Limits, known issues, debt |
| [AI_REFERENCE.md](AI_REFERENCE.md) | Dense technical brief for AI agents |

Exploration format (input) references:

- [`../exploration_save_format/HUMAN_REFERENCE.md`](../exploration_save_format/HUMAN_REFERENCE.md)
- [`../exploration_save_format/AI_REFERENCE.md`](../exploration_save_format/AI_REFERENCE.md)
- [`../EXPS_FORMAT_AND_PROJECT.md`](../EXPS_FORMAT_AND_PROJECT.md) (broader project notes)

---

## Repository layout (converter-relevant)

```
artifacts/
  blocks.txt                      # EXPS id → name/annotation table
  save*.dat                       # Sample worlds
  tools/
    export_bedrock_old.py         # Main converter
    exps_reader.py                # EXP1 reader + LZ4 + ChunkData
    world_ir.py                   # Optional full WorldIR
    mcpe_leveldb_write.mjs        # Node LevelDB batch writer
    diag_bedrock_axes.py          # Axis/debug helper
    node_modules/@jsprismarine/leveldb/
  docs/
    converter/                    # THIS documentation set
    exploration_save_format/      # Input format (do not duplicate)
  export/                         # Generated worlds
```

Paths in this documentation set are relative to `docs/converter/` unless noted otherwise. Source paths are given relative to the repository root (`artifacts/`).
