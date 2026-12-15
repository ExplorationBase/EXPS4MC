> **Canonical documentation moved to [`docs/EXPS_FORMAT_AND_PROJECT.md`](EXPS_FORMAT_AND_PROJECT.md)** (format + project, 2026-11-12). This file is kept as a historical recovery log.

# Exploration EXPS Save Format — Recovery Notes

**Status:** Active reverse-engineering.  
**Last update:** 2026-11-02  
**Sources:** `libExploration.so` (x86), 8 real `save*.dat`, symbols + disassembly.

---

## 1. Proven facts

### 1.1 Outer container (EXP1 / StorageFile)

| Offset | Size | Type | Proven meaning |
|--------|------|------|----------------|
| 0x00 | 4 | char[4] | `"EXP1"` magic |
| 0x04 | 4 | u32 | Always `1024` — page size |
| 0x08 | 4 | u32 | **Number of 1024-byte pages** in the file. `file_size == value * 1024` (verified on all 8 saves) |
| 0x0C | 4 | i32 | Always `-1` |
| 0x10 | 4 | u32 | Varies (not fully identified) |
| 0x14 | 4 | u32 | Always `1024` |
| 0x18 | 4 | u32 | `108` — size of GameHeader object |
| 0x1C | 108 | — | GameHeader payload (see §1.2) |
| 0x88 … 0x3FF | — | pad | zeros |
| **0x400** | — | — | Start of page-based object store |

This is a **page-oriented StorageFile**, not a simple sequential dump.  
API: `StorageFile::{Open, SetHeaderObject, GetHeaderObject, SetObject, GetObject, BeginTransaction, CommitTransaction, …}`.  
Page size is fixed at 1024 bytes.

### 1.2 GameHeader (108 bytes, starts at file 0x1C)

Written exclusively by `Game::SaveGameHeader` @ `0x0006aa30`  
Read exclusively by `Game::LoadGameHeader` @ `0x0006a550`  
Both use successive `Stream::ByteOrderSerialize(ptr, size)` calls (little-endian).

| GH off | File off | Size | Type | Proven / strongly supported meaning | Notes |
|--------|----------|------|------|-------------------------------------|-------|
| 0x00 | 0x1C | 4 | char[4] | `"EXPS"` | Magic |
| 0x04 | 0x20 | 4 | u32 | 0 | Always 0 in examined saves |
| 0x08 | 0x24 | 4 | u32 | **Version = 306 (0x132)** | Written as constant in Save; Load reads and checks `<= 0x132` / `>= 0x131` |
| 0x0C | 0x28 | 4 | u32 | Creation timestamp (unix) | save45 = 2016-03-16 |
| 0x10 | 0x2C | 4 | u32 | Last open/save timestamp | |
| 0x14 | 0x30 | 4 | u32 | size_param | 128 for most worlds; 48 for save02 (64-wide Flying) |
| 0x18 | 0x34 | 4 | i32 | minX (world bound) | |
| 0x1C | 0x38 | 4 | i32 | minZ | |
| 0x20 | 0x3C | 4 | i32 | maxX | |
| 0x24 | 0x40 | 4 | i32 | maxZ | |
| 0x28 | 0x44 | 4 | u32 | **TerrainType** | 0=Test/Flying, 1=Flat, 2=Earth (user-confirmed) |
| 0x2C | 0x48 | 4 | float | Generator param 1 | Non-zero only for type 0 (Flying); ≈0.309 in save02 |
| 0x30 | 0x4C | 4 | float | Generator param 2 | Non-zero only for type 0; ≈0.498 in save02 |
| 0x34 | 0x50 | 8 | u64/double? | Seed or large ID | Same value in save45 & save46; serialized as 8 bytes |
| 0x3C | 0x58 | 8 | u64 | (upper 4 bytes always 0) | Serialized as 8 bytes |
| 0x44 | 0x60 | 8 | u64 | (upper 4 bytes always 0) | Serialized as 8 bytes |
| 0x4C | 0x68 | 4 | float | Player X (candidate) | |
| 0x50 | 0x6C | 4 | float | Player Y (candidate) | Typical values 5.5–85.5 |
| 0x54 | 0x70 | 4 | float | Player Z (candidate) | |
| 0x58 | 0x74 | 4 | float | Orientation / other | |
| 0x5C | 0x78 | 4 | float | Orientation / other | |
| 0x60 | 0x7C | 4 | u32/float | 0 in all examined | |
| 0x64 | 0x80 | 4 | float | | |
| 0x68 | 0x84 | 4 | float | | |

**TerrainType mapping (proven by user + field values):**

| Value | Generator |
|-------|-----------|
| 0 | `TerrainGeneratorTest` (Flying Blocks) — save02 |
| 1 | `TerrainGeneratorFlat` — save03 |
| 2 | `TerrainGeneratorEarth` — save00/01/04/05/45/46 |

World horizontal size = maxX − minX (powers of two: 64, 128, 1024 observed; design range 128–4096).  
World height = **128** (design constant).

### 1.3 Chunk coordinate encoding

`GridData::EncodeWorldPos(int x, int z)` @ `0x000a0dc0`:

```
chunkX = floor(x / 16)   (with sign-aware rounding)
chunkZ = floor(z / 16)
key = ((chunkX + 0x8000) << 16) | (chunkZ + 0x8000)
```

Chunks are **16×16 columns** spanning full height 128.  
Object key is a single u32 used by `StorageFile::SetObject` / `GetObject`.

### 1.4 Chunk size formula

`GridData::ChunkDataSize()` @ `0x000a0e20`:

```
N = *(GridData + 0x5c)
return N*4096 + N*8192 + 0x210   // = N*12288 + 528
```

For N=8 → 32768*1 + 32768*2 + 528 = volume + 2×volume + overhead  
→ consistent with 16×16×128 = 32768 blocks, 1 byte ID + 2 bytes extra data per block.

### 1.5 Compression

Two independent compressors are used:

| Path | Compressor | Symbol |
|------|------------|--------|
| `Stream::SerializeCompressed` | zlib (`uncompress`) | used inside `GridData::Serialize` |
| `GridData::SaveChunk` | **LZ4** (`LZ4_compress`) | primary path for chunk persistence to StorageFile |

`SaveChunk` @ `0x000a1090`:
1. Calls `ChunkDataSize`
2. `LZ4_compress` of chunk payload
3. Writes 16-byte header (coords + compressed size) + compressed data
4. `StorageFile::SetObject(EncodeWorldPos(...), buffer, size)`

### 1.6 GridData::Serialize (partial)

@ `0x000814c0`. When stream is in write mode it:

1. `ByteOrderSerialize` of three u32 fields at GridData+0x44, +0x48, +0x4c
2. Writes a zero u32
3. `SerializeCompressed(ptr=GridData+0x74, size=GridData+0x88)` — first blob size S
4. `SerializeCompressed(ptr=GridData+0x78, size=2*S)` — second blob size 2S

→ strongly supports 1-byte block IDs + 2-byte per-block auxiliary data.

### 1.7 Key symbols (x86)

| Address | Symbol |
|---------|--------|
| 0x0006aa30 | `Game::SaveGameHeader` |
| 0x0006a550 | `Game::LoadGameHeader` |
| 0x0006a490 | `Game::SkipStorageHeader` |
| 0x0006add0 | `Game::UpdateAndSaveGameHeader` |
| 0x00064100 | `Game::GetSaveName` |
| 0x000814c0 | `GridData::Serialize` |
| 0x000a2230 | `GridData::Store` |
| 0x000a3810 | `GridData::Restore` |
| 0x000a0f70 | `GridData::LoadChunk` |
| 0x000a1090 | `GridData::SaveChunk` |
| 0x000a0dc0 | `GridData::EncodeWorldPos` |
| 0x000a0e20 | `GridData::ChunkDataSize` |
| 0x000e4350 | `StorageFile::SetObject` |
| 0x000e2f10 | `StorageFile::GetObject` |
| 0x000e2af0 | `StorageFile::SetHeaderObject` |
| 0x000e2960 | `StorageFile::GetHeaderObject` |
| 0x0003a060 | `LZ4_compress` |
| 0x000e4ec0 | `Stream::SerializeCompressed` (zlib) |

---

## 2. Working hypotheses (not yet proven)

1. GH+0x34 (8 bytes) is the world seed (same for save45/46).
2. GH+0x4C/50/54 are player position X/Y/Z; following floats are yaw/pitch or camera.
3. GH+0x2C/0x30 for TerrainType=0 are the two `float` arguments of `TerrainGeneratorTest::Init` (ground thickness related / floating-block percentage).
4. Field EXP1+0x10 is related to free-page list or object-index location.
5. The region after 0x400 contains a page directory / free-list / object index used by `StorageFile::FindElement` / `InsertElement`.
6. N in ChunkDataSize is a fixed or configurable “region factor”; for standard 16×16×128 chunks N=8.

---

## 3. Unknown / open questions

- Exact layout of the StorageFile page directory after offset 0x400 (index of objects, free pages, transaction state).
- Precise in-memory layout of a `GridData::Chunk` (order of block-ID array vs auxiliary data, lighting, etc.).
- Full call chain from UI save / auto-save → `GridData::Store` → `SaveChunk` → `StorageFile::SetObject` (no exported `Game::SaveGame`).
- Meaning of all floats after player position.
- Whether entities / inventory live inside the same StorageFile objects or elsewhere.
- Exact semantics of size_param (GH+0x14).

---

## 4. Verification log

| Claim | Evidence |
|-------|----------|
| file_size = pages×1024 | All 8 files exact match |
| TerrainType 0/1/2 | User confirmation + field values |
| save45 ctime 2016-03-16 | Matches user statement |
| Version always 306 | Constant write in SaveGameHeader + all files |
| Chunk key = EncodeWorldPos | Direct disassembly |
| LZ4 for chunks | Direct call in SaveChunk |
| zlib for Serialize path | SerializeCompressed → uncompress |

---



---

## 6. StorageFile physical layout (proven)

### 6.1 Page model

- Fixed page size **1024** bytes.
- Page 0 holds EXP1 header + GameHeader + padding to 1024.
- `EXP1+0x08` = total page count (= file_size / 1024).
- Every data page:

| Offset | Size | Meaning |
|--------|------|---------|
| 0 | 4 | next_page (i32). `-1` = end of object chain |
| 4 | 4 | object payload size (valid on **first** page of chain) |
| 8 | 1016 | payload bytes |

Multi-page objects: follow `next_page` until `-1`, concatenate `[8:]` segments, truncate to declared size.

### 6.2 Chunk object payload (before LZ4)

| Offset | Size | Type | Meaning |
|--------|------|------|---------|
| 0 | 4 | i32 | block X origin (multiple of 16) |
| 4 | 4 | i32 | block Z origin (multiple of 16) |
| 8 | 4 | u32 | 0 (unknown, always 0 so far) |
| 12 | 4 | u32 | compressed payload size |
| 16 | … | bytes | LZ4 block (raw, not frame) |

### 6.3 ChunkData layout after LZ4 (proven)

`GridData::ChunkDataSize()` = `N * 12288 + 528`  
where **N = size_param / 16** (GameHeader+0x14). Verified on all 8 saves.

| Field | Size | Type | Proven meaning |
|-------|------|------|----------------|
| block_ids | N×4096 | uint8[16×16×H] | Block IDs, H = N×16 = size_param |
| states | N×8192 | uint16[16×16×H] | Per-cell state (`SetCell` / `SetState`) |
| trail | 528 | bytes | Three sub-arrays: 256 + 256 + 16 (from NewChunk pointer setup). **Semantics unknown** |

| N | H (height) | Total size | Saves |
|---|------------|------------|-------|
| 3 | 48 | 37392 | save02 (Flying) |
| 8 | 128 | 98832 | all others examined |

**Memory layout (NewChunk @ 0xa0e40):**
```
chunk+0x0c → block_ids          (N×4096)
chunk+0x10 → states             (N×8192)
chunk+0x14 → trail[0..256)
chunk+0x18 → trail[256..512)
chunk+0x1c → trail[512..528)
```

**Indexing:** column-major with Y fastest within a column of height H:
`index = (lz * 16 + lx) * H + y` — consistent with observed solid-column profiles on Flat worlds.

**State flags observed in code:** bits `0x4000`, `0x2000`, `0x3c0` used by SetState/SetCell (lighting / occupancy related; full bitfield not yet mapped).

**Trail:** not a simple heightmap (does not match column tops). On Flat save03 entire trail is `0x04`. On Flying save02 trail is varied. Left as unknown.

### 6.4 Chunk grid

- Column size: **16 × 16 × 128**
- Key: `EncodeWorldPos` = `((floor(x/16)+0x8000)<<16) | (floor(z/16)+0x8000)`
- Worlds are sparse: only generated/modified chunks are stored.

### 6.5 Index

- `EXP1+0x10` points at a page used by the object index (B-tree / multi-level).
- Full `FindElement` reconstruction is **not done**.
- Prototype enumerates chunks by scanning page chains (heuristic), not via the index.

### 6.6 Prototype

`tools/exps_reader.py` — independent read-only reader:

```
python3 tools/exps_reader.py save02.dat --list-chunks
python3 tools/exps_reader.py save45.dat --list-chunks
python3 tools/exps_reader.py save03.dat --dump-chunk 0 0
```

Verified recovery counts:
- save02: 16/16 chunks
- save03: 64/64 chunks (128×128 Flat)
- save45: 2192 chunks (sparse 1024×1024 Earth)

---

## 7. Still unknown

- Semantics of the 528-byte trail (256+256+16 sub-arrays).
- Full StorageFile index tree (`FindElement` / `InsertElement`).
- Semantics of GH+0x34 (8-byte field), size_param, and all floats after player position candidates.
- Full bitfield of uint16 state values.
- Entity / inventory storage location.

## 5. Next steps

1. Recover StorageFile object-index format (pages after 0x400) by reading `FindElement` / `InsertElement` / `GetObject`.
2. Reconstruct exact Chunk binary layout from `CopyRegionsToChunk` / `CopyChunkToRegions` and LZ4 payload structure.
3. Confirm player-position fields by correlating with known in-game positions if available.
4. Map generator parameters for Flat and Flying completely.
5. Keep this document as the single source of proven vs hypothetical knowledge.



---

## 8. Chunk indexing, State bits, Trail (investigation log)

### 8.1 Indexing — evidence

**SetCell(int a, int b, int c, uint8 id, uint16 state)** @ `0x00076880`:

```
index = a + b * GridData[+0x44] + c * GridData[+0x50]
block_ids[index] = id
states[index]    = state   // as uint16
```

Strides `+0x44` / `+0x50` are world-level dimensions (set in Resize / init). Exact mapping of (a,b,c)→(x,y,z) still depends on those strides.

**CopyRegionsToChunk** @ `0x000a13a0` / **CopyChunkToRegions** @ `0x000a1150`:
- Inner loop copies **16 consecutive bytes** then advances destination by 16 and source by world stride `+0x44`.
- Strongly implies one horizontal axis of length 16 is contiguous in the chunk block array.

**Empirical (save00 Earth, save03 Flat):**
- Interpreting chunk as column-major `(lz*16+lx)*H+y` produces coherent solid columns (full-height stone columns observed).
- Y-major plane layout produces alternating 4-on/4-off patterns that do not match natural terrain.
- **Working assumption (high confidence):** within a chunk, layout is column-major with **Y fastest**, columns ordered over a 16×16 XZ grid. Exact X-major vs Z-major order of columns is **not yet proven**.

### 8.2 State (uint16) — evidence

| Mask | Bit(s) | Where used | Notes |
|------|--------|------------|-------|
| `0x4000` | 14 | `SetState` @ `0x00075e80` | Triggers hierarchical occupancy counter updates at `GridData+0x270/+0x278` (index>>4, >>8, >>12) |
| `0x2000` | 13 | `SetCell` @ `0x00076880` | Compared when block changes |
| `0x3c0` | 6–9 | `SetCell` | Nibble-sized field |
| `0xC000` (bits 14–15) | 14–15 | `CopyRegionsToChunk` (`and ch, 0xc0` on high byte of uint16) | Dirty/notify flags |
| `0x00C0` (bits 6–7) | 6–7 | subset of `0x03C0` | **Do not confuse with 0xC000** |

**Observed in real saves:**
- save03 (Flat): only values `0` and `32` (`0x0020` = bit 5). Bit 5 set on 512 cells.
- save02 (Flying): states dominated by `0` and `32` as well.

Bit 5 (`0x0020`) is **stored** in the save. Full semantic map of all 16 bits is **not complete**. Bits 13–14 appear to be runtime/dirty flags that may be recomputed; bit 5 appears content-related.

### 8.3 Trail (528 bytes) — evidence

From **NewChunk** pointer setup (proven layout):
| Sub-array | Offset in trail | Size | Chunk field |
|-----------|-----------------|------|-------------|
| trail_a | 0 | 256 | `chunk+0x14` |
| trail_b | 256 | 256 | `chunk+0x18` |
| trail_c | 512 | 16 | `chunk+0x1c` |

**CopyRegionsToChunk** @ `0x000a1500+` copies these **from world arrays**:
- trail_a ← region of `GridData+0x68` (byte array, 16×16 window)
- trail_b ← related array stepped by `+0x6c` / `+0x44`
- trail_c ← 4×u32 from `GridData+0x70` with stride `+0x58`

**Conclusion (proven):** trail is **persisted** with the chunk, not recomputed on load. It mirrors world-level side arrays.

**Semantics (not proven):**
- Values on Earth worlds cluster near 63–72 (plausible height-like).
- On Flat save03 entire trail is `0x04`.
- Direct equality with per-column max non-air height **fails** under both XZ column orders tested.
- Not assigned a name until a matching function (heightmap build / light column / occupancy) is identified.

### 8.4 Diagnostic tool

```
python3 tools/exps_reader.py save03.dat --diagnose 0 0
python3 tools/exps_reader.py save00.dat --diagnose 16 0
```

Emits ID histogram, state histogram + bit counts, trail stats, horizontal slices under column-major assumption, and writes `chunk_X_Z_diag.bin`.



---

## 9. Player and global data (GameHeader)

EntityPlayer::Save / Load @ `0x598a0` / `0x59890` are **empty stubs** (nop; ret).

Player pose is stored in GameHeader floats:

| GH offset | Observed role | Confidence |
|-----------|---------------|------------|
| +0x4C | pos X | high |
| +0x50 | pos Y (always *.5) | high |
| +0x54 | pos Z | high |
| +0x58 | pitch (degrees) | medium |
| +0x5C | yaw (degrees) | medium |
| +0x60 | 0.0 in all 8 saves | observed |
| +0x64 | unknown scalar | unknown |
| +0x34..+0x3B | seed candidate (identical in save45/46) | hypothesis |

No separate StorageFile object for inventory or entities has been identified.
See `docs/WORLD_IR.md` for the intermediate model.


---

## 10. Bounded audit (2026-11-02)

- `world_ir.py` **PASS** on all 8 saves (chunk counts 16…2268; IDs/states/trail/header/player/seed verified).
- Player X/Y/Z/pitch/yaw from GameHeader floats are **applied in `Game::SpawnPlayer`** (`0x6a3e0`).
- Inventory and entities are **out of scope** (not present in the game).
- Remaining unknown GH/trail fields are preserved raw in IR; safe to proceed to Bedrock Old exporter for blocks + player pose.
