# Exploration (EXP1 / EXPS) World Format & Converter Project

**Canonical documentation** for the Exploration Base (`com.explorationbase.exploration`) world save format and the EXPS→Bedrock conversion tooling in this repository.

| Field | Value |
|-------|-------|
| **Status** | Active reverse-engineering; production-usable reader + Bedrock exporter |
| **Last update** | 2026-11-12 |
| **Primary binary** | `libExplorationLite_x86.so` (Ghidra decompile: `ghidra/libExplorationLite_x86.so.c`) |
| **Proven on saves** | `save00`–`save09`, `save45`, `save46` (+ older variants) |
| **Audience** | Humans and AI agents |

### Confidence markers (used throughout)

| Marker | Meaning |
|--------|---------|
| **[P]** Proven | Observed in all examined saves *and* matched to decompile / symbols |
| **[S]** Strong | Consistent across saves; decompile supports interpretation |
| **[H]** Hypothesis | Plausible; not fully verified |
| **[U]** Unknown | Observed field; semantics not established |

AI agents: treat **[P]** and **[S]** as safe to implement against; do not invent semantics for **[U]** fields—preserve raw bytes.

---

## Table of contents

1. [Project overview](#1-project-overview)
2. [Game & engine context](#2-game--engine-context)
3. [File container: EXP1 StorageFile](#3-file-container-exp1-storagefile)
4. [GameHeader (EXPS)](#4-gameheader-exps)
5. [Page store & objects](#5-page-store--objects)
6. [Chunk object layout](#6-chunk-object-layout)
7. [Cell indexing & GridData](#7-cell-indexing--griddata)
8. [Materials (`blocks.txt`)](#8-materials-blockstxt)
9. [Per-cell uint16 state](#9-per-cell-uint16-state)
10. [Liquids (water & lava)](#10-liquids-water--lava)
11. [Player pose](#11-player-pose)
12. [Terrain generators](#12-terrain-generators)
13. [Related engine systems (Ghidra map)](#13-related-engine-systems-ghidra-map)
14. [Bedrock converter](#14-bedrock-converter)
15. [Tool reference](#15-tool-reference)
16. [Worked examples](#16-worked-examples)
17. [Open questions](#17-open-questions)
18. [AI agent quick reference](#18-ai-agent-quick-reference)

---

## 1. Project overview

### 1.1 Goals

- Fully document the **EXP1/EXPS** on-disk world format (not only the subset needed for Minecraft export).
- Provide a **read-only Python reader** (`tools/exps_reader.py`) that reconstructs chunks without the original engine.
- Provide an **EXPS → Minecraft Bedrock** exporter (`tools/export_bedrock_old.py`) that streams large Earth worlds, preserves orientations, liquids (including dual-layer water/lava logging), and player pose.

### 1.2 Repository layout (conversion-relevant)

```
artifacts/
  blocks.txt                 # EXPS material table → Bedrock names
  save*.dat                  # Real world samples
  docs/
    EXPS_FORMAT_AND_PROJECT.md   # THIS FILE (canonical)
    SAVE_FORMAT.md               # Earlier recovery notes (superseded for format)
    WORLD_IR.md                  # Intermediate representation notes
    EXPORT_BEDROCK_OLD.md        # Exporter design notes
  tools/
    exps_reader.py               # EXP1 reader + LZ4 block inflate
    export_bedrock_old.py        # Bedrock SubChunk v8 + LevelDB exporter
    world_ir.py                  # Optional full World IR load
    mcpe_leveldb_write.mjs       # Node LevelDB writer (@jsprismarine/leveldb)
    node_modules/@jsprismarine/leveldb/
  ghidra/
    libExplorationLite_x86.so.c           # Full decompile (~139k lines)
    libExplorationLite_x86.so-functions.csv
    libExplorationLite_x86.so-strings.csv
    libExplorationLite_x86.so-dynsym.csv
  export/                    # Generated .mcworld outputs
```

### 1.3 What is *not* in the save

**[P]** From decompile + IR audit:

- No inventory / item stacks persisted in examined saves.
- `EntityPlayer::Save` / `Load` @ `0x598a0` / `0x59890` are empty stubs.
- No separate entity StorageFile objects identified; runtime entities are recreated.
- No lighting maps stored in the chunk trail in a proven way (trail semantics **[U]**).

---

## 2. Game & engine context

| Item | Value |
|------|-------|
| Package | `com.explorationbase.exploration` (Android) |
| Native lib | `libExplorationLite` / `libExploration` (C++) |
| World file | User-visible `saveNN.dat` — raw EXP1 container |
| Page size | **1024** bytes **[P]** |
| Chunk horizontal size | **16 × 16** blocks **[P]** |
| Default world height | **128** (`size_param`); Flying/Test uses **48** **[P]** |
| Endianness | Little-endian throughout **[P]** |
| Chunk compression | **LZ4 block** (not LZ4 frame; not zlib) **[P]** |
| Alternate stream path | `Stream::SerializeCompressed` uses **zlib** `compress`/`uncompress` in 64 KiB chunks — used by some serialize paths, **not** by the on-disk chunk objects examined **[P]** |

### Key Ghidra symbols (addresses in `libExplorationLite_x86.so`)

| Symbol | Address | Role |
|--------|---------|------|
| `Game::LoadGameHeader` | `0x0007bb50` | Read 108-byte GameHeader |
| `Game::SaveGameHeader` | `0x0007c030` | Write GameHeader; forces version `0x132` (306) |
| `Game::SpawnPlayer` | `0x0007b9e0` | Applies GH floats → local player entity |
| `GridData::Serialize` | `0x000929d0` | Grid serialize path |
| `GridData::SetCell` | `0x00087d80` | Place block id + state |
| `GridData::SetLiquidState` | `0x000a9720` | Merge liquid bits into cell state |
| `GridData::GetWaterBlockHeight` | `0x0009b4a0` | Liquid presence / height queries |
| `GridData::NewChunk` | `0x000b2380` | Allocate chunk buffers |
| `GridData::CopyRegionsToChunk` | `0x000b28e0` | Copy world window → chunk + trail |
| `TerrainGeneratorEarth::AddLiquidSource` | `0x000fc490` | Writes water `0xe000` or lava `0xc3c0` |
| `Stream::SerializeCompressed` | `0x000f9840` | zlib chunked compress/decompress |
| `StorageFile::*` | `0x000f6c70+` | Page-oriented object store |

---

## 3. File container: EXP1 StorageFile

### 3.1 File-level header (page 0)

**[P]** `file_size == num_pages * 1024` on every examined save.

| File offset | Size | Type | Meaning |
|-------------|------|------|---------|
| 0x00 | 4 | char[4] | Magic `"EXP1"` |
| 0x04 | 4 | u32 | Page size = **1024** |
| 0x08 | 4 | u32 | **Number of pages** |
| 0x0C | 4 | i32 | Always `-1` **[S]** |
| 0x10 | 4 | u32 | Index / free-list related **[H]** (varies) |
| 0x14 | 4 | u32 | Always `1024` **[S]** |
| 0x18 | 4 | u32 | GameHeader object size = **108** |
| 0x1C | 108 | — | **GameHeader** payload (see §4) |
| 0x88 … 0x3FF | — | pad | Zeros to end of page 0 |
| **0x400** | — | — | Start of page-based object store (page index 1) |

API surface (decompile): `StorageFile::{Open, Close, SetHeaderObject, GetHeaderObject, SetObject, GetObject, BeginTransaction, CommitTransaction, CancelTransaction, …}`.

### 3.2 SkipStorageHeader

`Game::SkipStorageHeader` accepts either magic `EXPS` (`0x53505845`) or outer `EXP1` (`0x31505845`) when scanning streams — both appear in engine paths.

---

## 4. GameHeader (EXPS)

**[P]** Written only by `Game::SaveGameHeader` @ `0x0007c030`.  
**[P]** Read only by `Game::LoadGameHeader` @ `0x0007bb50`.  
Both use successive `Stream::ByteOrderSerialize(ptr, size)` (little-endian).

**Size:** 108 bytes. Embedded at file offset `0x1C`.

| GH off | File off | Size | Type | Meaning | Conf |
|--------|----------|------|------|---------|------|
| 0x00 | 0x1C | 4 | char[4] | `"EXPS"` | **[P]** |
| 0x04 | 0x20 | 4 | u32 | 0 | **[S]** |
| 0x08 | 0x24 | 4 | u32 | **Version = 306 (`0x132`)** — Save always writes 306; Load accepts `≥ 0x131` / `≤ 0x132` | **[P]** |
| 0x0C | 0x28 | 4 | u32 | Creation unix time | **[P]** |
| 0x10 | 0x2C | 4 | u32 | Last open/save unix time | **[P]** |
| 0x14 | 0x30 | 4 | u32 | **`size_param`** = world height in blocks (128 normal, 48 Flying) | **[P]** |
| 0x18 | 0x34 | 4 | i32 | minX (world bound) | **[P]** |
| 0x1C | 0x38 | 4 | i32 | minZ | **[P]** |
| 0x20 | 0x3C | 4 | i32 | maxX | **[P]** |
| 0x24 | 0x40 | 4 | i32 | maxZ | **[P]** |
| 0x28 | 0x44 | 4 | u32 | **TerrainType**: 0=Test/Flying, 1=Flat, 2=Earth | **[P]** |
| 0x2C | 0x48 | 4 | f32 | Generator param 1 (Flying: ground-related) | **[S]** |
| 0x30 | 0x4C | 4 | f32 | Generator param 2 (Flying: float density) | **[S]** |
| 0x34 | 0x50 | 8 | u64/bytes | Seed candidate (identical on save45/46) | **[H]** |
| 0x3C | 0x58 | 8 | — | **[U]** | |
| 0x44 | 0x60 | 8 | — | **[U]** | |
| 0x4C | 0x68 | 4 | f32 | **Player X** | **[P]** |
| 0x50 | 0x6C | 4 | f32 | **Player Y** (typically `*.5`) | **[P]** |
| 0x54 | 0x70 | 4 | f32 | **Player Z** | **[P]** |
| 0x58 | 0x74 | 4 | f32 | Pitch (degrees) → entity +0xc0 | **[S]** |
| 0x5C | 0x78 | 4 | f32 | Yaw (degrees) → entity +0xc4 | **[S]** |
| 0x60 | 0x7C | 4 | f32 | 0.0 in all examined saves | **[S]** |
| 0x64 | 0x80 | 4 | f32 | Version-dependent (see Load path) | **[S]** |
| 0x68 | 0x84 | 4 | f32 | Version-dependent | **[S]** |

**Version gate in Load:** if `version < 0x132`, fields at +0x64/+0x68 are derived from low bytes of +0x34; else they are serialized explicitly.

**SpawnPlayer mapping [P]:**

```
entity+0x18 ← GH+0x50  (Y)   // note: decompile order X/Y/Z assignment
entity+0x1c ← GH+0x54  (Z)
entity+0x20 ← GH+0x58  (next float)
entity+0xc0 ← GH+0x5c  (rotation component)
entity+0xc4 ← GH+0x60
```

Practical exporter mapping used successfully in-game: pos = `(GH+0x4C, GH+0x50, GH+0x54)`, rot = `(pitch GH+0x58, yaw GH+0x5C)`.

---

## 5. Page store & objects

### 5.1 Page structure **[P]**

Every page with index ≥ 1:

| Offset | Size | Meaning |
|--------|------|---------|
| 0 | 4 | `next_page` (i32). `-1` = end of object chain |
| 4 | 4 | Object payload size (valid on **first** page of the chain) |
| 8 | 1016 | Payload bytes |

Multi-page objects: follow `next_page`, concatenate `[8:]` segments, truncate to declared size.

### 5.2 Object index **[H]/[U]**

A full `FindElement` / B-tree style index is **not** reimplemented in the Python reader. Enumeration is by **scanning page chains** and accepting payloads that LZ4-decompress to the expected chunk size. This is sufficient for all examined worlds but is not a bit-exact mirror of the engine’s index.

`EXP1+0x10` is believed related to the index root or free list **[H]**.

### 5.3 Chunk object (before decompression) **[P]**

| Offset | Size | Type | Meaning |
|--------|------|------|---------|
| 0 | 4 | i32 | Block X origin (multiple of 16) |
| 4 | 4 | i32 | Block Z origin (multiple of 16) |
| 8 | 4 | u32 | Often 0 **[U]** |
| 12 | 4 | u32 | Compressed payload size |
| 16 | … | bytes | **LZ4 block** compressed chunk body |

Key identity is the `(x, z)` pair (engine: world-position encode).

---

## 6. Chunk object layout

### 6.1 Decompressed size **[P]**

```
N = size_param / 16          # e.g. 128/16 = 8, or 48/16 = 3
decompressed_size = N * 12288 + 528
                  = N * (4096 + 8192) + 528
```

| Region | Size | Type | Meaning |
|--------|------|------|---------|
| `block_ids` | `N * 4096` | u8 × (16×16×H) | Material indices |
| `states` | `N * 8192` | u16 × (16×16×H) | Per-cell state |
| `trail` | 528 | bytes | Side arrays (see §6.3) |

`H = size_param` (128 or 48).

### 6.2 Volume order **[P]**

Default index (exporter default, matches in-game axes for examined saves):

```
index = lx + 16 * y + 16 * H * lz
  lx, lz ∈ [0, 16)
  y ∈ [0, H)
```

Optional mirror (`--swap-xz`):

```
index = lz + 16 * y + 16 * H * lx
```

### 6.3 Trail (528 bytes) **[S]** structure, **[U]** semantics

From `NewChunk` / `CopyRegionsToChunk`:

| Trail off | Size | Chunk field | Source (GridData) |
|-----------|------|-------------|-------------------|
| 0 | 256 | `chunk+0x14` | region of `GridData+0x68` |
| 256 | 256 | `chunk+0x18` | related array |
| 512 | 16 | `chunk+0x1c` | 4×u32 from `GridData+0x70` |

**[P]** Trail is **persisted**, not recomputed on load.  
**[U]** Exact meaning (heightmap / light / occupancy). Values often ~63–72 on Earth; Flat save03 trail is mostly `0x04`. Not required for block export.

---

## 7. Cell indexing & GridData

### 7.1 Runtime GridData

In-memory world is a dense 3D grid with strides at `GridData+0x44`, `+0x48`, `+0x50` (used heavily by generators and fluid code). Chunks are 16×16 windows copied via `CopyRegionsToChunk`.

### 7.2 SetCell

`GridData::SetCell(this, x, y, z, uchar blockId, ushort state)` — primary mutation API.

### 7.3 Serialization paths

- **On-disk chunks:** LZ4 block compress of the layout in §6.
- **`Stream::SerializeCompressed`:** zlib, 64 KiB windows, length-prefixed; used by generic stream serialization, not the chunk blobs in `save*.dat`.

---

## 8. Materials (`blocks.txt`)

### 8.1 File role

`blocks.txt` is the project’s **material table**: maps EXPS numeric block id → human/Bedrock name (with optional state annotations in trailing comments).

Format (whitespace-separated columns; trailing `#` comment holds the name):

```
<id> ... numeric columns ... <name or * name>
```

The reader uses the **comment / last token** via `_parse_blocks_txt_comment` → `_resolve_name_and_states`.

### 8.2 Name aliases (always applied)

In `export_bedrock_old.NAME_ALIASES` (non-exhaustive):

| Source name | Bedrock name |
|-------------|--------------|
| `ice` | **`packed_ice`** (always — does not melt) |
| `melon` | `melon_block` |
| `snow` | `snow_layer` |
| `snow_block` | `snow` |
| `sugar_cane` | `reeds` |
| `oak_door` | `wooden_door` |
| `oak_fence_gate` | `fence_gate` |
| `oak_trapdoor` | `trapdoor` |
| `stone_slab` | `normal_stone_slab` |
| … | … |

### 8.3 Material struct in engine **[S]**

Decompile treats `Material` as a fixed-size record (`0x22` bytes stride in `SetLiquidState`). Fields include liquid-related height helpers: `Material::MinWaterHeight`, `Material::MaxWaterHeight`.

---

## 9. Per-cell uint16 state

**[P]** Each cell stores a little-endian `uint16` parallel to its block id.

### 9.1 Bit layout (proven composite)

| Bits | Mask | Role | Conf |
|------|------|------|------|
| 0–1 | `0x0003` | Direction / facing (0..3) | **[P]** |
| 2 | `0x0004` | Secondary (slab top, door open, end_rod axis, …) | **[S]** |
| 3 | `0x0008` | Tertiary (trapdoor open / upside-down, …) | **[S]** |
| 5 | `0x0020` | Content occupancy (often ignored for export) | **[H]** |
| 6–9 | `0x03C0` | **Lava presence** path when water bit clear | **[P]** |
| 10–12 | `0x1C00` | **Liquid level** 0..7 (0 = full source) | **[P]** |
| 13 | `0x2000` | **Water presence** | **[P]** |
| 6–13 | `0x3FC0` | Combined liquid field used by `SetLiquidState` | **[P]** |

`ConfigureState` builds facing/open bits from trace hits and material class (`pbVar6[1]` material type codes 2,3,6,7,8,9,10, …).

### 9.2 Direction mapping (exporter)

```
cardinal: 0→south, 1→west, 2→north, 3→east   # used for doors, etc.
weirdo_direction (stairs): mapped via _DIR_TO_WEIRDO
```

Applied in `apply_exps_state()` for stairs, slabs, doors, trapdoors, fence gates, end rods, etc.

---

## 10. Liquids (water & lava)

### 10.1 Engine writes **[P]**

`TerrainGeneratorEarth::AddLiquidSource`:

```c
if (LiquidType == 0)  // water
    GridData::SetState(..., 0xe000);  // bit13 + full level field pattern
else                  // lava
    GridData::SetState(..., 0xc3c0);  // lava bits without water bit
```

`GridData::SetLiquidState` merges `param_4 & 0x3fc0` into the existing state when the material allows liquids.

`GetWaterBlockHeight` returns **0** only when **both** water bit (`0x2000`) and lava bits (`0x3c0` without water) are clear — primary detection used by the exporter.

### 10.2 Detection rules (exporter)

```python
level = (state & 0x1C00) >> 10          # 0..7
if state & 0x2000:   kind = "water"
elif state & 0x03C0: kind = "lava"
else:                kind = None
```

### 10.3 Bedrock mapping

| EXPS cell | Bedrock primary | Bedrock secondary (SubChunk storage 1) |
|-----------|-----------------|------------------------------------------|
| air + water level 0 | `water` depth 0 | — |
| air + water level N | `flowing_water` depth N | — |
| air + lava level 0 | `lava` depth 0 | — |
| air + lava level N | `flowing_lava` depth N | — |
| **solid + water** | solid | **`water` / `flowing_water` + depth** |
| **solid + lava** | solid | **`lava` / `flowing_lava` + depth** |

Bedrock waterlogging is **not** primarily a `waterlogged=` block state; it is a **second block storage** in SubChunk format version 8 (`storage_count = 2`). Through editing, any block can hold fluid on layer 1. Official `liquid_detection` documents water only; lava on layer 1 is unofficial but observed to render.

### 10.4 SubChunk encoding

```
[version=8][storage_count=1|2]
  storage0: (bitsPerBlock<<1) + indices + palette NBT
  storage1: same, only if any secondary non-air
```

---

## 11. Player pose

**[P]** Stored only in GameHeader floats (§4).  
**[P]** Applied in `Game::SpawnPlayer`.  
**[P]** No inventory persistence in examined data.

Exporter writes:

- `level.dat` → `player` compound (pos/rot/gamemode)
- LevelDB key `~local_player` → full player NBT with **Operator** abilities
- World default `playerPermissionsLevel = 1` (Member) for joining friends

Permission levels: `0=Visitor`, `1=Member`, `2=Operator`.

---

## 12. Terrain generators

| TerrainType | Name | Generator notes |
|-------------|------|-----------------|
| 0 | Test / Flying | `size_param=48`; float params at GH+0x2C/0x30; small bounds |
| 1 | Flat | Flat layers; surface measured for Bedrock `FlatWorldLayers` |
| 2 | Earth | `TerrainGeneratorEarth::Generate` — shape, grass/water, trees, mushrooms, liquid sources |

Bedrock exporter mapping:

| EXPS | Bedrock `Generator` |
|------|---------------------|
| Earth (2) | Infinite (1) + deepslate fill y=-64..-1 |
| Flat/Test (1/0) | Flat (2); layers aligned to measured surface Y |

---

## 13. Related engine systems (Ghidra map)

### 13.1 Fluids & mesh

- `WaterNeedFace{X,Y,Z}{P,N}` — face culling for water/lava meshes  
- `IsFlowAllowed{X,Y,Z}{P,N}` — flow propagation tests  
- `GetWaterFlowDirection`, `AddWaterFace`, `AddBlockFace`  
- `IsUnderwater`, `GetNearUnderwaterCells`  
- `OnLadder`, `TraceBox`, `TracePoint`

### 13.2 Grid editing

- `FillCells`, `FillState`, `FindFirstUsedCell`, `GetCellsCoords`  
- `MarkModifiedRegions`  
- Entity sets: `AddEntitySet`, `CreateEntity`, `DeleteAllEntities`

### 13.3 Storage / IO

- `StorageFile` page cache (`PageCache`)  
- Transactions around header updates (`UpdateAndSaveGameHeader`)  
- Screenshot + header touch on save paths

### 13.4 Materials UI

- `EntityPlayerSet::GetSelectedMaterial` / `SelectMaterial`  
- `UIGridModelMtl::GetMaterials`

---

## 14. Bedrock converter

### 14.1 Pipeline

```
saveXX.dat
  → ExpsReader (pages → LZ4 → ChunkData)
  → per-cell: exp_to_block → apply_exps_state → resolve_exps_liquid
  → SubChunk v8 (1 or 2 storages)
  → LevelDB batch write (node @jsprismarine/leveldb)
  → level.dat + ~local_player
  → zip as .mcworld
```

Streaming: chunks processed without full WorldIR; LevelDB flushed every `batch_chunks` (default 40). Required for Earth saves (~2k+ present chunks, bounds up to 64×64 chunk cells).

### 14.2 Stability mode (`--stability`)

**Default** keeps Exploration-faithful blocks.  
**`--stability`** optional remaps:

| From | To |
|------|-----|
| `end_rod` | `light_block_14` (invisible light level 14) |
| `birch_pressure_plate` | `white_carpet` |
| `dark_oak_pressure_plate` | `brown_carpet` |

**Always on (all modes):** `ice` → `packed_ice`.

### 14.3 Permissions

| Scope | Setting |
|-------|---------|
| Host `~local_player` | Operator (2), full build/mine/doors/containers/op/teleport |
| World default | Member (1) for friends joining |
| Ability tags | Vanilla names: `build`, `mine`, `doorsandswitches`, … (not `maybuild`) |

### 14.4 Dependencies

- Python 3 + `nbtlib`
- Node.js + `tools/node_modules/@jsprismarine/leveldb`
- No `/tmp` requirement for conversion (tools live under `tools/`)

---

## 15. Tool reference

### 15.1 `exps_reader.py`

```bash
python3 tools/exps_reader.py save09.dat
python3 tools/exps_reader.py save09.dat --list-chunks
python3 tools/exps_reader.py save03.dat --diagnose 0 0
```

API:

- `ExpsReader(data)` — header + page walk  
- `iter_chunks()` → `(x, z, header, decompressed, start_page)`  
- `ChunkData.from_bytes(dec, height=)` — ids / states / trail

### 15.2 `export_bedrock_old.py`

```bash
# Default (faithful)
python3 tools/export_bedrock_old.py save09.dat -o export --name EXPS_save09

# Stability remaps
python3 tools/export_bedrock_old.py save09.dat -o export --name EXPS_save09_stability --stability

# Options
--max-chunks N
--batch-chunks 40
--swap-xz
--legacy          # LegacyTerrain 0x30 instead of SubChunk 0x2F
--generator 0|1|2 # force Old/Infinite/Flat
```

### 15.3 `world_ir.py`

Optional full in-memory IR for diagnostics; **not** required for large exports (OOM risk on Earth).

---

## 16. Worked examples

### 16.1 Sample worlds in this repo

| File | Pages | Terrain | H | Bounds (block) | Notes |
|------|------:|---------|--:|----------------|-------|
| save00.dat | 846 | Earth | 128 | ±512..512² | Medium Earth |
| save01.dat | 493 | Earth | 128 | ±512..512² | |
| save02.dat | 50 | Flying | 48 | 0..64² | |
| save03.dat | 68 | Flat | 128 | ±64..64² | |
| save09.dat | 76 | Flat | 128 | ±64..64² | Liquids + waterlogged slabs test |
| save45.dat | 5339 | Earth | 128 | ±512..512² | Large; needs streaming |
| save46.dat | 5501 | Earth | 128 | ±512..512² | Large |

Actual stored chunk count ≪ bound area (sparse).

### 16.2 Liquid state examples (save09)

| State (dec) | Hex-ish | Kind | Level | Result |
|-------------|---------|------|------:|--------|
| 8224 | `0x2020` | water | 0 | `water` |
| 9248 | | water | 1 | `flowing_water` depth 1 |
| 15392 | | water | 7 | `flowing_water` depth 7 |
| 992 | | lava | 0 | `lava` |
| 3040 | | lava | 2 | `flowing_lava` depth 2 |

Solid + water at levels 0–7 on oak slabs → dual-layer secondary storage.

### 16.3 Minimal parse (Python)

```python
from pathlib import Path
from exps_reader import ExpsReader, ChunkData

r = ExpsReader(Path("save09.dat").read_bytes())
print(r.summary())  # version, terrain, bounds, size_param
for x, z, hdr, dec, page in r.iter_chunks():
    cd = ChunkData.from_bytes(dec, height=r.size_param)
    # cd.block_ids: bytes len 16*16*H
    # cd.states: bytes len 16*16*H*2
    break
```

---

## 17. Open questions

1. Full StorageFile object index / free-list layout after page 0 (**[U]**).  
2. Precise semantics of chunk **trail** 528 bytes (**[U]**).  
3. GH fields at +0x3C, +0x44, and seed packing at +0x34 (**[H]**).  
4. Whether any save version stores entities or inventory (none found in v306 samples).  
5. Complete material type enum (`Material[1]` values used in `ConfigureState`).  
6. Exact Flying generator param meanings beyond “thickness / float %” (**[H]**).  
7. Whether `light_block_14` (1.21+ split id) should fall back to `light_block` + `block_light_level` for older clients.

---

## 18. AI agent quick reference

### Do

- Treat version **306**, page size **1024**, LZ4 **block** (not frame) as fixed.  
- Index cells as `lx + 16*y + 16*H*lz` unless `--swap-xz`.  
- Detect liquids with `0x2000` (water) / `0x03C0` (lava) and level `(state>>10)&7`.  
- Export solid+fluid via **SubChunk second storage**, not only `waterlogged=true`.  
- Stream Earth worlds; never load full WorldIR for save45/46-class sizes.  
- Preserve unknown GH/trail bytes when writing round-trip tools.  
- Keep conversion dependencies under `tools/` (no ephemeral `/tmp`-only tooling).

### Don’t

- Assume zlib for chunk payloads.  
- Assume Java-style `waterlogged` is the Bedrock mechanism of record.  
- Drop liquid level when waterlogging (use flowing_* + depth on layer 1).  
- Rely on `EntityPlayer::Save` — it is empty.  
- Invent inventory from the save file.

### Critical constants

```
EXP1_MAGIC = b"EXP1"
EXPS_MAGIC = b"EXPS"
PAGE = 1024
VERSION = 306
EXPS_LIQUID_WATER_BIT = 0x2000
EXPS_LIQUID_LAVA_BITS = 0x03C0
EXPS_LIQUID_LEVEL_MASK = 0x1C00
CHUNK_TRAIL = 528
chunk_bytes = (H//16)*12288 + 528
```

### Primary code entry points

| Task | Entry |
|------|--------|
| Parse save | `tools/exps_reader.py` → `ExpsReader` |
| Export Bedrock | `tools/export_bedrock_old.py` → `export_world` |
| Material map | `blocks.txt` + `load_blocks_txt` |
| Decompile truth | `ghidra/libExplorationLite_x86.so.c` |

---

## Appendix A — Relation to older docs

| File | Role after this document |
|------|--------------------------|
| `docs/SAVE_FORMAT.md` | Historical recovery log; prefer this file for format |
| `docs/WORLD_IR.md` | IR design notes; still useful for field preservation policy |
| `docs/EXPORT_BEDROCK_OLD.md` | Early exporter notes; CLI/behavior superseded by §14–15 |

## Appendix B — Ghidra artifact index

| File | Contents |
|------|----------|
| `ghidra/libExplorationLite_x86.so.c` | Full C decompile |
| `ghidra/libExplorationLite_x86.so-functions.csv` | Symbol, address, signature, size |
| `ghidra/libExplorationLite_x86.so-strings.csv` | Extracted strings |
| `ghidra/libExplorationLite_x86.so-dynsym.csv` | Dynamic symbols |

---

*End of canonical documentation. When extending the format understanding, update confidence markers and §17 open questions in the same commit as code changes.*
