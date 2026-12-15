# Input and Output Formats

This document describes how the converter **interacts** with formats. Full Exploration save-format specification lives in [`../exploration_save_format/`](../exploration_save_format/). Do not treat this file as a replacement for that specification.

---

## Input: Exploration EXPS

### Container

- File is a multiple of 1024-byte pages.
- Page 0: EXP1 header + embedded 108-byte GameHeader (`EXPS` magic).
- Pages ≥ 1: linked object payloads (`next_page`, `object_size`, fragment).

The converter does **not** rewrite or validate the full official index tree. It recovers chunk objects by scanning page chains (`ExpsReader.iter_page_objects` / `iter_chunks`).

### GameHeader fields consumed

| Field | Use in converter |
|-------|------------------|
| `size_param` | World height H; chunk volume size |
| `min_x`, `min_z`, `max_x`, `max_z` | LimitedWorld bounds / origin when Generator=0 |
| `terrain_type` | Auto Generator selection |
| `field_34` (8 bytes) | Seed candidate → `RandomSeed` |
| floats @ +0x4C | Player position and rotation |
| version, timestamps | Logged in meta; not required for geometry |

### Chunk payload (after LZ4)

```
block_ids[N * 4096]     # uint8, H = N*16
states[N * 8192]        # uint16 LE per cell
trail[528]              # 256 + 256 + 16; not interpreted by export
```

Indexing for export: `lx + 16*y + (16*H)*lz` (see [ALGORITHMS.md](ALGORITHMS.md)).

Trail bytes are preserved in `ChunkData` / `ChunkIR` but **not** mapped to Bedrock lighting or biomes.

### blocks.txt

Runtime material table. Converter uses:

- Column 0: integer EXPS id
- Trailing comment: Bedrock-oriented name + optional `(key:value)` annotations

All other columns (UV, collision flags, etc.) are ignored by the exporter.

---

## Output: Minecraft Bedrock

### World folder layout

```
<name>/
  level.dat
  levelname.txt
  exps_export_meta.json
  db/                 # LevelDB (CURRENT, MANIFEST-*, *.ldb / *.log as produced by @jsprismarine/leveldb)
```

Plus sibling `<name>.mcworld` (zip of the folder contents).

### level.dat (selected fields)

Written little-endian via nbtlib (`write_level_dat`):

| Key | Value / policy |
|-----|----------------|
| `LevelName` | `--name` or `EXPS_<stem>` |
| `Generator` | 0 Old / 1 Infinite / 2 Flat |
| `GameType` | 1 (Creative) |
| `RandomSeed` | from EXPS `field_34` |
| `StorageVersion` | 10 |
| `NetworkVersion` | 766 |
| `SpawnX/Y/Z` | rounded player pos (clamped for Old) |
| `LimitedWorldWidth/Depth` | power-of-two chunk counts (Old only; else 0) |
| `LimitedWorldOriginX/Y/Z` | SW origin (Old only) |
| `FlatWorldLayers` | measured stack for Flat; minimal otherwise |
| `lastOpenedWithVersion` | `[1,17,40,0,0]` |
| `InventoryVersion` | `"1.21.50"` |
| `baseGameVersion` | `"*"` |
| `MinimumCompatibleClientVersion` | `[1,16,0,0,0]` |
| `playerPermissionsLevel` / `permissionsLevel` | 1 (Member defaults) |
| abilities | Creative-oriented world defaults; host elevated in `~local_player` |

Version strategy: pretends pre-1.18 last-opened so clients can run height migration / World Update, while modern InventoryVersion and unlocked baseGameVersion avoid hard 1.16 compatibility lock.

### LevelDB keys (per chunk column)

| Tag | Sub | Content |
|-----|-----|---------|
| `0x2F` | section Y (i8) | SubChunk v8 (modern path) |
| `0x30` | — | LegacyTerrain 83200 bytes (`--legacy`) |
| `0x2D` | — | Heightmap (512) + biomes (256) |
| `0x2C` | — | single byte `40` |
| `0x36` | — | i32 `2` |

Key encoding: `struct.pack("<ii", cx, cz) + bytes([tag]) [+ struct.pack("<b", sub)]`.

Global: `~local_player` → player NBT (operator abilities, position, rotation).

### SubChunk v8 binary layout (export)

```
u8 version = 8
u8 storage_count = 1 or 2
storage_0:
  u8 bits_per_block_and_flags = (8 << 1)
  indices[4096] padded to 4-byte multiple
  u32 palette_len
  palette_len × NBT compounds (name, states, version)
storage_1: same, only if any liquid secondary cell non-air
```

Block order inside storage: `bi = (lx<<8)|(lz<<4)|ly`.

### LegacyTerrain (`0x30`)

83200 bytes classic PE layout (blocks 32768 + data 16384 + sky 16384 + block light 16384). Height > 128 truncated; PE index `x*2048 + z*128 + y`. Numeric IDs from `NAME_TO_PE` (unmapped → stone).

### Meta file

`exps_export_meta.json` records: format flavor, source path, chunk count, generator mapping, flat surface Y, limited size, index order string, batch size, stability flag, and free-form notes. Diagnostic only; not required by the game.

---

## Compatibility notes

- Client must accept StorageVersion 10 SubChunks (or LegacyTerrain if `--legacy`).
- Dual-layer liquids require a client that understands secondary SubChunk storage (modern Bedrock).
- If a world appears in the list but fails to open with a storage error, the historical note in older docs mentioned trying alternate LevelDB backends; the current path uses `@jsprismarine/leveldb` exclusively.

See [ALGORITHMS.md](ALGORITHMS.md) for encoding procedures and [LIMITATIONS.md](LIMITATIONS.md) for known gaps.
