# Architecture

## Overview

The converter is a one-way pipeline:

```
EXPS file (*.dat)
    │
    ▼
ExpsReader (exps_reader.py)
  - EXP1 header + GameHeader
  - page-chain object recovery
  - LZ4 block decompress → chunk volumes
    │
    ├──────────────────────────────┐
    ▼                              ▼
export_world()                 (optional) WorldIR
  streaming path               full in-memory IR
    │
    ▼
per-chunk:
  ChunkData → block_ids + states
  mapping (blocks.txt) + apply_exps_state + liquids
  encode_subchunk / encode_legacy_terrain
  LevelDB key/value pairs
    │
    ▼
batched flush → mcpe_leveldb_write.mjs → db/
write_level_dat → level.dat
zip → .mcworld
```

The **production path** is streaming (`export_world` in `tools/export_bedrock_old.py`). `WorldIR` (`tools/world_ir.py`) is retained for diagnostics and full-load analysis; it is not required for export and is not used by the default streaming path for large worlds.

---

## Components

### 1. `tools/exps_reader.py` — input layer

| Symbol | Role |
|--------|------|
| `lz4_block_decompress` | Minimal LZ4 block (not frame) inflate; no external dependency |
| `ChunkData` | Structured view of one decompressed chunk: `block_ids`, `states`, trail segments |
| `encode_world_pos` / `decode_chunk_key` | EXPS chunk key helpers (mirrors `GridData::EncodeWorldPos`) |
| `ExpsReader` | Parse EXP1 + GameHeader; iterate page objects and chunks |

**Design choice:** Object enumeration uses a recovery heuristic (scan page chains by size/next pointers) rather than a full reimplementation of the engine’s multi-level index tree. This is sufficient for all examined saves but is not a byte-perfect index walk. See [LIMITATIONS.md](LIMITATIONS.md).

GameHeader fields used by the converter: version, timestamps, `size_param` (height), bounds, `terrain_type`, gen params, seed candidate (`field_34`), player floats at `+0x4C`.

### 2. `tools/export_bedrock_old.py` — conversion core

Single large module containing:

- Block table loaders and name/state resolution (`load_blocks_txt`, `NAME_ALIASES`, `DEFAULT_STATES`, stability remaps).
- EXPS `uint16` → Bedrock state overlay (`apply_exps_state`) and liquid detection (`detect_exps_liquid`, `resolve_exps_liquid`).
- Volume indexing (`exp_index`).
- SubChunk v8 encoder (`encode_subchunk`, `_encode_block_storage`) and optional LegacyTerrain (`encode_legacy_terrain`).
- Flat surface sampling and `FlatWorldLayers` JSON.
- Deepslate fill under Infinite worlds (sections −4..−1).
- `write_level_dat`, local player NBT.
- Streaming orchestration (`export_world`, `_chunk_to_pairs`, `_flush_leveldb_pairs`).
- CLI (`main`).

Constants of note:

- `LEVELDB_BATCH_CHUNKS = 40`
- `BLOCK_VERSION = 17959425` (palette NBT version field)

### 3. `tools/mcpe_leveldb_write.mjs` — LevelDB backend

Small Node script using vendored `@jsprismarine/leveldb`. Accepts a directory and a JSON array of `{key, value}` hex pairs, opens/creates the DB, writes a batch, flushes, closes.

Chosen because pure-Python LevelDB options (`plyvel` with `compression=None`, etc.) were historically unreliable across Bedrock client builds. The Node path produces Mojang-compatible stores for the tested clients.

### 4. `tools/world_ir.py` — optional IR

Builds a full `WorldIR` (meta, bounds, generator, player, all chunks as `ChunkIR`) for inspection or future non-streaming consumers. Memory cost scales with chunk count; Earth saves with ~2000 chunks should prefer the streaming exporter.

### 5. `blocks.txt`

External material table: one line per EXPS block ID. The converter reads the trailing comment (name + optional parenthetical annotations such as `(lit:true)`, `(half:upper)`) and builds `(bedrock_name, states)` pairs. Aliases and default states live in the exporter module.

### 6. Diagnostics

- `tools/diag_bedrock_axes.py` — small helper for axis/order experiments.
- `exps_export_meta.json` written into each output world.

---

## Data flow (streaming export)

1. Load entire EXPS file into memory as `bytes` (files are typically tens of MB; large Earth saves ~5 MB compressed pages but expand when decoded).
2. Construct `ExpsReader`; read GameHeader for height, bounds, terrain type, player pose.
3. Load `blocks.txt` → mapping; optionally apply stability remaps.
4. Decide Bedrock `Generator` (auto or forced).
5. If Flat: stream a sample of chunks to measure surface Y; rebuild reader; build `FlatWorldLayers`.
6. Write `level.dat` and `levelname.txt`.
7. For each chunk from `iter_chunks()`:
   - `ChunkData.from_bytes`
   - `_chunk_to_pairs` → list of hex KV pairs (SubChunks `0x2F`, heightmap/biomes `0x2D`, version tags, optional LegacyTerrain `0x30`)
   - Accumulate; every `batch_chunks` call `_flush_leveldb_pairs` (temp JSON + `node` writer).
8. For Old generator only: fill missing LimitedWorld columns with air SubChunks.
9. Write `~local_player`.
10. Final flush; write `exps_export_meta.json`; zip to `.mcworld`.

---

## Module dependency graph

```
export_bedrock_old.py
  ├── exps_reader.py          (ExpsReader, ChunkData, TERRAIN)
  ├── world_ir.py             (import only; optional diagnostics)
  ├── nbtlib                  (level.dat, palette NBT, player)
  ├── blocks.txt              (runtime data)
  └── mcpe_leveldb_write.mjs  (subprocess + @jsprismarine/leveldb)

world_ir.py
  └── exps_reader.py

exps_reader.py
  └── (stdlib only)
```

There is no package install step for the converter itself; scripts are run from the repository with `sys.path` injection for sibling modules.

---

## Design decisions (summary)

| Decision | Rationale | Location |
|----------|-----------|----------|
| Streaming + batch LevelDB | Earth saves ~2k chunks; full IR + all pairs in RAM was heavy | `export_world`, `LEVELDB_BATCH_CHUNKS` |
| Page-chain scan vs index tree | Index tree not fully reimplemented; scan recovers all chunks in samples | `ExpsReader.iter_page_objects` |
| Dual SubChunk storage for liquids | Matches Bedrock waterlog model; EXPS stores liquid in state bits on air or solid | `resolve_exps_liquid`, `encode_subchunk` |
| Always ice → packed_ice | Prevents melt near light sources in Bedrock | `NAME_ALIASES` / mapping path |
| Generator auto-map Earth→Infinite, Flat→Flat | Matches user expectation; LimitedWorld only when forced | `export_world` |
| Player yaw +180° | Empirically aligns Exploration facing with Bedrock | `export_world` / `write_level_dat` |
| Node LevelDB writer | Compatibility with Bedrock client storage expectations | `mcpe_leveldb_write.mjs` |

Cross-references: algorithms in [ALGORITHMS.md](ALGORITHMS.md), formats in [FORMATS.md](FORMATS.md), API surface in [API.md](API.md).
