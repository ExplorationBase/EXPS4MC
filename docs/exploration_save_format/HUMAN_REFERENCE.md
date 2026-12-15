# Exploration Save Format — Human Reference

**Subject:** Original on-disk world format of *Exploration* (`com.explorationbase.exploration`, native library `libExplorationLite` / `libExploration`).  
**Scope:** Only the original game implementation. No converter architecture, no Minecraft mapping rules, no project-specific tooling.  
**Sources used for this document:**  
- Full Ghidra decompile of `libExplorationLite_x86.so` (`ghidra/libExplorationLite_x86.so.c` and companion CSVs)  
- Real save files `save00.dat` … `save09.dat`, `save45.dat`, `save46.dat` and older variants  
- Cross-checks between write paths (`Save*`) and read paths (`Load*`)  

**Confidence markers used throughout**

| Marker | Meaning |
|--------|---------|
| **[P]** | Proven — present in every examined save *and* matched to decompiled symbols / control flow |
| **[S]** | Strong — consistent across saves; decompile supports the interpretation |
| **[H]** | Hypothesis — plausible from code and data, not fully closed |
| **[U]** | Unknown — field exists; semantics not established |

A reader who has only this document and a binary save should be able to understand the container, locate the world header, recover every chunk, and interpret the per-cell data that the original engine persists.

---

## 1. Overview of the persistence model

Exploration does not write a linear “world dump”. It uses a custom **page-oriented object store** called `StorageFile`.

- The file is a sequence of fixed-size pages of **1024 bytes**.  
- Page 0 holds a short outer header plus the **GameHeader** object (the world-level metadata).  
- All other data (primarily terrain chunks) are stored as **named objects**. An object is identified by a 32-bit key and may span multiple pages.  
- Terrain is divided into **16×16 columns** that span the full world height. Each such column is one object.  
- The payload of a chunk object is compressed with the **LZ4 block** algorithm (not the LZ4 frame format, not zlib).  
- Endianness is **little-endian** everywhere the engine serialises multi-byte values via `Stream::ByteOrderSerialize`.

Key engine entry points (addresses inside `libExplorationLite_x86.so`):

| Symbol | Address | Role |
|--------|---------|------|
| `Game::LoadGameHeader` | `0x0007bb50` | Deserialise the 108-byte GameHeader |
| `Game::SaveGameHeader` | `0x0007c030` | Serialise the GameHeader (always forces version 306) |
| `Game::UpdateAndSaveGameHeader` | `0x0007c3d0` | Refresh player pose / timestamps and write header |
| `GridData::EncodeWorldPos` | `0x000a0dc0` | Map block (x,z) → 32-bit object key |
| `GridData::DecodeWorldPos` | (adjacent) | Inverse of the above |
| `GridData::ChunkDataSize` | `0x000a0e20` | Compute uncompressed chunk size from height parameter |
| `GridData::NewChunk` | `0x000b2380` | Allocate the in-memory chunk buffer layout |
| `GridData::SaveChunk` | `0x000b25d0` | LZ4-compress + `StorageFile::SetObject` |
| `GridData::LoadChunk` | `0x000b24b0` | `StorageFile::GetObject` + LZ4-decompress |
| `GridData::CopyRegionsToChunk` | `0x000b28e0` | Copy a 16×16 window from the live grid into a chunk |
| `StorageFile::Open` / `SetObject` / `GetObject` / `FindElement` | `0x000f6c70` … | Page store implementation |
| `Stream::ByteOrderSerialize` | `0x000f9770` | Little-endian primitive I/O |
| `Stream::SerializeCompressed` | `0x000f9840` | zlib path (used by some generic streams, **not** by the on-disk chunk objects examined) |

The same structures that are written are the ones that are read; there is no separate “export” representation inside the original game.

---

## 2. Outer container — EXP1 StorageFile

### 2.1 File-level header (page 0)

**[P]** On every examined save the relation  
`file_size == num_pages × 1024`  
holds exactly.

| File offset | Size | Type | Meaning | Conf |
|-------------|------|------|---------|------|
| 0x00 | 4 | char[4] | Magic `"EXP1"` | **[P]** |
| 0x04 | 4 | u32 | Page size = **1024** | **[P]** |
| 0x08 | 4 | u32 | Number of pages in the file | **[P]** |
| 0x0C | 4 | i32 | Always `-1` in examined files | **[S]** |
| 0x10 | 4 | u32 | Index-root / free-list related value | **[H]** |
| 0x14 | 4 | u32 | Always `1024` | **[S]** |
| 0x18 | 4 | u32 | Size of the header object = **108** | **[P]** |
| 0x1C | 108 | — | **GameHeader** payload (see §3) | **[P]** |
| 0x88 … 0x3FF | — | pad | Zeros to the end of page 0 | **[P]** |
| **0x400** | — | — | First data page (page index 1) | **[P]** |

When a brand-new file is created (`StorageFile::Open` with a size argument), the engine writes a zero-filled page-0 image that already contains the `"EXP1"` magic, the page-size fields and a sentinel value of `-1` at offset 0x0C / 0x10.

### 2.2 Data pages (index ≥ 1)

**[P]** Layout of every subsequent page:

| Offset inside page | Size | Meaning |
|--------------------|------|---------|
| 0 | 4 | `next_page` (i32). Value `-1` terminates the chain that belongs to one object |
| 4 | 4 | Object payload size (meaningful on the **first** page of a chain) |
| 8 | 1016 | Payload bytes |

A multi-page object is recovered by following the `next_page` links and concatenating the 1016-byte payload segments, then truncating to the size declared on the first page.

### 2.3 Object identity and lookup

Objects are addressed by a single `uint32` key.  
For terrain chunks the key is produced by `GridData::EncodeWorldPos` (see §4).  

Lookup is performed by `StorageFile::FindElement` (`0x000f7660`). The function walks a multi-level index stored in the page cache. Nodes are of two kinds (type 0 / type 1) and contain sorted key arrays that are searched with binary search. The concrete on-disk layout of the index nodes is still only partially reconstructed **[H]/[U]**; practical enumeration of all chunks can be performed by scanning every page chain and accepting any payload that LZ4-decompresses to the expected chunk size.

Transactions (`BeginTransaction` / `CommitTransaction` / `CancelTransaction`) guard header updates and object writes.

---

## 3. GameHeader (EXPS)

**[P]** Exactly 108 bytes.  
Written exclusively by `Game::SaveGameHeader`.  
Read exclusively by `Game::LoadGameHeader`.  
Both functions issue a sequence of `Stream::ByteOrderSerialize` calls; the order of fields is therefore the authoritative layout.

### 3.1 Field table

| GH offset | File offset | Size | Type | Meaning | Conf |
|-----------|-------------|------|------|---------|------|
| 0x00 | 0x1C | 4 | char[4] | Magic `"EXPS"` | **[P]** |
| 0x04 | 0x20 | 4 | u32 | Always 0 in examined saves | **[S]** |
| 0x08 | 0x24 | 4 | u32 | **Version**. Save always writes `306` (`0x132`). Load accepts values in `[0x131, 0x132]` for the modern path; older values trigger a different, shorter read path. | **[P]** |
| 0x0C | 0x28 | 4 | u32 | Creation Unix timestamp | **[P]** |
| 0x10 | 0x2C | 4 | u32 | Last open / save Unix timestamp | **[P]** |
| 0x14 | 0x30 | 4 | u32 | **`size_param`** — world height in blocks (128 for normal worlds, 48 for the Flying/Test generator) | **[P]** |
| 0x18 | 0x34 | 4 | i32 | `minX` (inclusive world bound) | **[P]** |
| 0x1C | 0x38 | 4 | i32 | `minZ` | **[P]** |
| 0x20 | 0x3C | 4 | i32 | `maxX` (exclusive in practice for the observed power-of-two sizes) | **[P]** |
| 0x24 | 0x40 | 4 | i32 | `maxZ` | **[P]** |
| 0x28 | 0x44 | 4 | u32 | **TerrainType**: 0 = Test/Flying, 1 = Flat, 2 = Earth | **[P]** |
| 0x2C | 0x48 | 4 | f32 | Generator parameter 1 (non-zero only for TerrainType 0) | **[S]** |
| 0x30 | 0x4C | 4 | f32 | Generator parameter 2 (non-zero only for TerrainType 0) | **[S]** |
| 0x34 | 0x50 | 8 | bytes | Seed / large identifier candidate (identical on save45 & save46) | **[H]** |
| 0x3C | 0x58 | 8 | bytes | Unknown; upper 4 bytes frequently zero | **[U]** |
| 0x44 | 0x60 | 8 | bytes | Unknown; upper 4 bytes frequently zero | **[U]** |
| 0x4C | 0x68 | 4 | f32 | Player X | **[P]** |
| 0x50 | 0x6C | 4 | f32 | Player Y (commonly ends in `.5`) | **[P]** |
| 0x54 | 0x70 | 4 | f32 | Player Z | **[P]** |
| 0x58 | 0x74 | 4 | f32 | Pitch (degrees) | **[S]** |
| 0x5C | 0x78 | 4 | f32 | Yaw (degrees) | **[S]** |
| 0x60 | 0x7C | 4 | f32 | 0.0 in all examined saves | **[S]** |
| 0x64 | 0x80 | 4 | f32 | Version-dependent (see below) | **[S]** |
| 0x68 | 0x84 | 4 | f32 | Version-dependent | **[S]** |

### 3.2 Version handling inside LoadGameHeader

- If the version field is less than `0x115`, a short legacy path is taken that fills many fields with hard-coded defaults.  
- If the version is in `[0x115, 0x132]`, the full modern layout is read.  
- When version `< 0x132`, the two floats at GH+0x64 / GH+0x68 are **derived** from the low bytes of the 8-byte field at GH+0x34 instead of being read from the stream.  
- Save always writes the constant `0x132` and the two final floats explicitly.

### 3.3 Player pose

**[P]** The five floats starting at GH+0x4C are the only persistent player data.  
`Game::SpawnPlayer` copies them into the local player entity:

- position components → entity offsets `+0x18`, `+0x1c`, `+0x20`  
- rotation components → entity offsets `+0xc0`, `+0xc4`

`EntityPlayer::Save` / `EntityPlayer::Load` are empty stubs. No inventory, health or other entity state is written to the examined saves.

### 3.4 World dimensions

- Horizontal extent = `maxX − minX` (observed values: 64, 128, 1024).  
- Vertical extent = `size_param` (128 or 48).  
- The design constant for ordinary worlds is height 128.

---

## 4. Chunk coordinate encoding

**[P]** `GridData::EncodeWorldPos(int x, int z)`:

```text
if (z < 0) z += 15;
if (x < 0) x += 15;
chunkX = x >> 4;          // arithmetic, after the bias
chunkZ = z >> 4;
key = ((chunkZ + 0x8000) << 16) | (chunkX + 0x8000);
```

`DecodeWorldPos` is the exact inverse:

```text
x = ((key & 0xffff) - 0x8000) * 16;
z = ((key >> 16) - 0x8000) * 16;
```

The resulting key is the argument passed to `StorageFile::SetObject` / `GetObject`.  
A chunk therefore always covers a 16×16 column of the world grid, from y = 0 to y = `size_param − 1`.

---

## 5. In-memory chunk layout and on-disk compression

### 5.1 Size formula

**[P]** `GridData::ChunkDataSize()`:

```text
N = *(int *)(GridData + 0x5c);          // = size_param / 16
return N * 0x3000 + 0x210;              // = N*12288 + 528
```

For a normal world (`size_param = 128`) → `N = 8` → uncompressed size **98304 + 528 = 98832** bytes.  
For the Flying generator (`size_param = 48`) → `N = 3` → **36864 + 528 = 37392** bytes.

### 5.2 Buffer layout produced by NewChunk

**[P]** From the allocation and pointer arithmetic inside `GridData::NewChunk`:

```text
chunk + 0x00   : i32   origin X (block units, multiple of 16)
chunk + 0x04   : i32   origin Z
chunk + 0x08   : u32   flags (bit 0 set when any cell carries liquid bits)
chunk + 0x0C   : ptr   → block_ids   (uint8  × 16×16×H)
chunk + 0x10   : ptr   → states      (uint16 × 16×16×H)
chunk + 0x14   : ptr   → trail_a     (256 bytes)
chunk + 0x18   : ptr   → trail_b     (256 bytes)
chunk + 0x1C   : ptr   → trail_c     (16 bytes = 4×u32)
```

The three trail regions are consecutive and total **528** bytes. They are copied from corresponding arrays inside the live `GridData` by `CopyRegionsToChunk` and are **written to disk**; they are not recomputed on load.

### 5.3 Volume indexing

**[P]** The linear index used by `CopyRegionsToChunk` and by the cell-mutation APIs treats the 16×16×H volume as:

```text
index = y + H * (lx + 16 * lz)
  lx, lz ∈ [0, 16)
  y     ∈ [0, H)
```

(The same formula appears in the reverse direction when a chunk is copied back into the dense grid.)

### 5.4 On-disk chunk object (before decompression)

**[P]** Layout written by `SaveChunk` and expected by `LoadChunk`:

| Offset | Size | Type | Meaning |
|--------|------|------|---------|
| 0 | 4 | i32 | Block-space origin X |
| 4 | 4 | i32 | Block-space origin Z |
| 8 | 4 | u32 | Flags / reserved (often 0) |
| 12 | 4 | u32 | Length of the compressed payload that follows |
| 16 | … | bytes | **LZ4 block** compressed data |

`SaveChunk` calls `LZ4_compress` on the contiguous region that begins at the block-id pointer and spans the whole `ChunkDataSize` bytes, then stores the four header words and the compressed blob via `StorageFile::SetObject`.

`LoadChunk` retrieves the object, verifies that the stored origin matches the requested coordinates, then calls `LZ4_uncompress` into the pre-allocated chunk buffer.

### 5.5 Alternate compression path (not used for these objects)

`Stream::SerializeCompressed` implements a zlib-based scheme that processes data in 64 KiB windows with length prefixes. It is used by generic stream serialisation inside the engine but **does not** appear in the chunk objects stored inside the examined `.dat` files.

---

## 6. Per-cell data

### 6.1 Block identifier

**[P]** One `uint8` per cell.  
The value is an index into the material table that the engine loads at start-up (`GridData::LoadMaterials` / `Material::Init`).  
The original game never stores a string name; only the numeric index is persisted.

### 6.2 State word

**[P]** One little-endian `uint16` per cell, parallel to the block-id array.

Observed bit fields (composite of generator writes, `SetLiquidState`, mesh builders and orientation logic):

| Bits | Mask | Role | Conf |
|------|------|------|------|
| 0–1 | `0x0003` | Cardinal direction / facing (0…3) | **[P]** |
| 2 | `0x0004` | Secondary flag (slab top half, door open state, end-rod axis, …) | **[S]** |
| 3 | `0x0008` | Tertiary flag (trapdoor open / upside-down, …) | **[S]** |
| 5 | `0x0020` | Content / occupancy related | **[H]** |
| 6–9 | `0x03C0` | Lava-related field when the water bit is clear | **[P]** |
| 10–12 | `0x1C00` | Liquid level 0…7 (0 = source / full) | **[P]** |
| 13 | `0x2000` | Water presence | **[P]** |
| 6–13 | `0x3FC0` | Combined liquid field manipulated by `SetLiquidState` | **[P]** |

`TerrainGeneratorEarth::AddLiquidSource` writes the constants:

- water source → state `0xe000`  
- lava source → state `0xc3c0`

`GridData::SetLiquidState` merges the incoming liquid bits (`param_4 & 0x3fc0`) into the existing state word when the material permits liquids.

### 6.3 Trail arrays

**[P]** Present on disk, size 528 bytes.  
**[U]** Exact semantic meaning (height-map candidates, light, occupancy masks, …).  
Observed values on Flat worlds are frequently constant (`0x04`); on Earth worlds they vary in the range roughly 60–80 for the first two 256-byte regions.

They are required for a bit-exact round-trip of a chunk but are not needed merely to recover block identities and liquid states.

---

## 7. Data that exist at run time but are not persisted

**[P]** From empty stubs, missing object keys and IR audits of the examined saves:

- Player inventory and item stacks  
- Entity instances other than the local player pose stored in the GameHeader  
- Lighting maps (no separate light object and no proven light channel inside the chunk trail)  
- Fluid simulation state beyond the static liquid bits already present in the per-cell `uint16`  
- UI selection, camera matrices, temporary mesh caches  

The engine rebuilds transient structures on load from the persisted grid and the GameHeader.

---

## 8. Terrain generators (context for the header fields)

| TerrainType value | Internal name | Characteristic |
|-------------------|---------------|----------------|
| 0 | `TerrainGeneratorTest` (Flying Blocks) | `size_param = 48`; two non-zero float parameters at GH+0x2C / 0x30 |
| 1 | `TerrainGeneratorFlat` | Flat layers; bounds typically ±64 |
| 2 | `TerrainGeneratorEarth` | Full procedural terrain, trees, mushrooms, liquid sources |

The generator type is stored only in the GameHeader; the actual terrain is materialised into the chunk objects.

---

## 9. Related engine systems that interact with the save format

- **Material system** — `Material` records (fixed stride) supply liquid-height helpers (`MinWaterHeight`, `MaxWaterHeight`) and face-culling flags used while the mesh is built from the loaded grid.  
- **Fluid mesh** — a large family of `WaterNeedFace*`, `IsFlowAllowed*`, `AddWaterFace` functions read the same state bits that are stored in the chunk.  
- **Grid mutation** — `SetCell`, `FillCells`, `MarkModifiedRegions` keep the dense in-memory grid coherent; dirty regions are later flushed through `CopyRegionsToChunk` → `SaveChunk`.  
- **Page cache** — `PageCache` sits under `StorageFile` and supplies the pages that `FindElement` / `GetObject` / `SetObject` operate on.

None of these systems introduce additional on-disk objects beyond the GameHeader and the per-chunk objects already described.

---

## 10. Worked example (save03.dat — Flat world)

```text
File size          : 69632 bytes = 68 × 1024
Magic              : EXP1
Pages              : 68
GameHeader magic   : EXPS
Version            : 306
size_param         : 128
Bounds             : minX=-64, minZ=-64, maxX=64, maxZ=64
TerrainType        : 1 (Flat)
Player position    : ≈ (-23.90, 5.5, 6.04)
```

Expected uncompressed chunk size = 8×12288 + 528 = 98832 bytes.  
Any object whose LZ4-decompressed payload has exactly this length and whose 16-byte header contains an origin that is a multiple of 16 is a terrain chunk of this world.

---

## 11. Open questions and limitations

**Confirmed unknowns**

- Precise on-disk layout of the multi-level object index nodes used by `FindElement`.  
- Semantic meaning of the three trail arrays (256 + 256 + 16).  
- Exact interpretation of the three 8-byte fields at GH+0x34 / 0x3C / 0x44 (seed candidate is only a hypothesis).  
- Whether any non-chunk objects (other than the header) are ever written by the original game under normal play.

**Documentation boundaries**

- Material numeric identifiers are treated as opaque indices; no claim is made about a canonical name table belonging to the original binary.  
- Older version paths (< 0x115) are described only to the extent they appear in `LoadGameHeader`; no sample saves of those versions were available for verification.  
- The document describes the format as implemented by the examined `libExplorationLite_x86.so` build; later or earlier native builds may differ.

---

*End of Human Reference.*
