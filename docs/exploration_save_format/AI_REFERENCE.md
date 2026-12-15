# Exploration Save Format — AI Reference

**Purpose:** Strict technical specification for implementing a reader or writer of the original Exploration world format.  
**Independence:** Self-contained. No dependency on any converter project, Minecraft mapping, or external name tables.  
**Binary under analysis:** `libExplorationLite_x86.so` (Ghidra decompile).  
**Endianness:** Little-endian for all multi-byte fields written through `Stream::ByteOrderSerialize`.  
**Page size:** 1024 bytes fixed.

Confidence tags: **[P]** proven, **[S]** strong, **[H]** hypothesis, **[U]** unknown.

---

## 1. File container

### 1.1 Top-level layout

```
offset 0x0000  EXP1_Header          (page 0, 1024 bytes)
offset 0x0400  DataPage[1..]        (each 1024 bytes)
```

Constraint **[P]**:

```
file_size == num_pages * 1024
```

### 1.2 EXP1_Header (page 0)

```
Offset  Size  Type     Field
0x00    4     char[4]  magic = "EXP1"
0x04    4     u32      page_size = 1024
0x08    4     u32      num_pages
0x0C    4     i32      sentinel = -1                 [S]
0x10    4     u32      index_or_free                 [H]
0x14    4     u32      page_size_again = 1024        [S]
0x18    4     u32      header_object_size = 108
0x1C    108   bytes    GameHeader (see §2)
0x88    888   bytes    zero padding to 0x400
```

### 1.3 DataPage (page index ≥ 1)

```
Offset  Size  Type     Field
0x00    4     i32      next_page   (-1 = end of object chain)
0x04    4     u32      object_size (valid on first page of chain)
0x08    1016  bytes    payload_fragment
```

Reconstruction of a multi-page object:

```
buf = empty
page = first_page_of_object
size = page.object_size
while true:
    buf.append(page.payload_fragment)
    if page.next_page == -1: break
    page = load_page(page.next_page)
return buf[0:size]
```

### 1.4 Object store API (engine)

| Method | Address | Behaviour |
|--------|---------|-----------|
| `StorageFile::Open` | `0x000f6d20` / `0x000f7140` | Open or create; initialises page 0 |
| `StorageFile::SetHeaderObject` | `0x000f7470` | Write GameHeader into page 0 |
| `StorageFile::GetHeaderObject` | `0x000f72e0` | Read GameHeader |
| `StorageFile::SetObject` | `0x000f8cd0` | Insert/replace object by uint32 key |
| `StorageFile::GetObject` | `0x000f7890` | Retrieve object by key |
| `StorageFile::FindElement` | `0x000f7660` | Multi-level index lookup (binary search on sorted keys) |
| `StorageFile::DeleteObject` | `0x000f8be0` | Remove object |
| `Begin/Commit/CancelTransaction` | `0x000f70d0`… | Atomicity for header & object updates |

Index node layout is multi-level (type-0 / type-1 nodes with sorted key arrays). Full reconstruction of the index is **[H]/[U]**; scanning page chains and testing LZ4 size is sufficient for complete chunk recovery on all examined saves.

---

## 2. GameHeader (108 bytes)

### 2.1 Serialisation order (authoritative)

`Game::SaveGameHeader` (`0x0007c030`) always writes the following sequence via `ByteOrderSerialize`:

```
1. 4 bytes  magic "EXPS"
2. 4 bytes  field_04 = 0
3. 4 bytes  version = 0x132 (306)          // forced constant
4. 4 bytes  creation_unix
5. 4 bytes  last_unix
6. 4 bytes  size_param                     // height
7. 4 bytes  minX (i32)
8. 4 bytes  minZ (i32)
9. 4 bytes  maxX (i32)
10. 4 bytes maxZ (i32)
11. 4 bytes terrain_type
12. 4 bytes gen_param_1 (f32)
13. 4 bytes gen_param_2 (f32)
14. 8 bytes field_34
15. 8 bytes field_3C
16. 8 bytes field_44
17. 4 bytes player_x (f32)
18. 4 bytes player_y (f32)
19. 4 bytes player_z (f32)
20. 4 bytes pitch (f32)
21. 4 bytes yaw (f32)
22. 4 bytes field_60 (f32)                 // 0.0 observed
23. 4 bytes field_64 (f32)
24. 4 bytes field_68 (f32)
```

### 2.2 Field table

| Off | Size | Type | Name | Notes | Conf |
|-----|------|------|------|-------|------|
| 0x00 | 4 | char[4] | magic | `"EXPS"` | **[P]** |
| 0x04 | 4 | u32 | zero | | **[S]** |
| 0x08 | 4 | u32 | version | Save writes 306; Load accepts 0x131–0x132 | **[P]** |
| 0x0C | 4 | u32 | creation_time | Unix | **[P]** |
| 0x10 | 4 | u32 | last_time | Unix | **[P]** |
| 0x14 | 4 | u32 | size_param | Height (128 or 48) | **[P]** |
| 0x18 | 4 | i32 | minX | | **[P]** |
| 0x1C | 4 | i32 | minZ | | **[P]** |
| 0x20 | 4 | i32 | maxX | | **[P]** |
| 0x24 | 4 | i32 | maxZ | | **[P]** |
| 0x28 | 4 | u32 | terrain_type | 0=Test, 1=Flat, 2=Earth | **[P]** |
| 0x2C | 4 | f32 | gen_param_1 | Non-zero only for type 0 | **[S]** |
| 0x30 | 4 | f32 | gen_param_2 | Non-zero only for type 0 | **[S]** |
| 0x34 | 8 | bytes | field_34 | Seed candidate | **[H]** |
| 0x3C | 8 | bytes | field_3C | | **[U]** |
| 0x44 | 8 | bytes | field_44 | | **[U]** |
| 0x4C | 4 | f32 | player_x | | **[P]** |
| 0x50 | 4 | f32 | player_y | | **[P]** |
| 0x54 | 4 | f32 | player_z | | **[P]** |
| 0x58 | 4 | f32 | pitch | degrees | **[S]** |
| 0x5C | 4 | f32 | yaw | degrees | **[S]** |
| 0x60 | 4 | f32 | field_60 | 0.0 | **[S]** |
| 0x64 | 4 | f32 | field_64 | version-dependent | **[S]** |
| 0x68 | 4 | f32 | field_68 | version-dependent | **[S]** |

### 2.3 Load path version gates (`Game::LoadGameHeader` @ `0x0007bb50`)

```
read magic
if magic != "EXPS": fail
read zero, version
if version < 0x115:
    // short legacy path – many fields receive hard-coded defaults
else if version < 0x133:
    read full modern layout
    if version < 0x132:
        field_64 = (float)(field_34 & 0xff)
        field_68 = (float)((field_34 >> 8) & 0xff)
    else:
        read field_64, field_68
```

### 2.4 Player pose mapping

```
entity+0x18 ← player_y
entity+0x1c ← player_z
entity+0x20 ← next float after player_z (pitch in practice)
entity+0xc0 ← yaw component
entity+0xc4 ← remaining rotation component
```

(Exact assignment order taken from the update path that copies local-player entity fields into the GameHeader before calling `SaveGameHeader`.)

---

## 3. Chunk key encoding

### 3.1 Encode (`GridData::EncodeWorldPos` @ `0x000a0dc0`)

```c
uint32 EncodeWorldPos(int x, int z) {
    if (z < 0) z += 15;
    if (x < 0) x += 15;
    uint32 cx = (x >> 4) + 0x8000;
    uint32 cz = (z >> 4) + 0x8000;
    return (cz << 16) | cx;
}
```

### 3.2 Decode

```c
void DecodeWorldPos(uint32 key, int *x, int *z) {
    *x = ((key & 0xffff) - 0x8000) * 16;
    *z = ((key >> 16) - 0x8000) * 16;
}
```

Resulting key is the argument to `SetObject` / `GetObject`.

---

## 4. Chunk size and buffer layout

### 4.1 Uncompressed size (`GridData::ChunkDataSize` @ `0x000a0e20`)

```
N = size_param / 16          // 8 for height 128, 3 for height 48
uncompressed_size = N * 12288 + 528
```

### 4.2 In-memory Chunk (NewChunk @ `0x000b2380`)

```
struct Chunk {
    int32  origin_x;          // +0x00
    int32  origin_z;          // +0x04
    uint32 flags;             // +0x08  (bit 0 = any liquid)
    uint8 *block_ids;         // +0x0C  → N*4096 bytes
    uint16 *states;           // +0x10  → N*8192 bytes
    uint8 *trail_a;           // +0x14  → 256 bytes
    uint8 *trail_b;           // +0x18  → 256 bytes
    uint32 *trail_c;          // +0x1C  → 4 × uint32 (16 bytes)
};
```

Total payload that is LZ4-compressed = `block_ids` … end of `trail_c` = `ChunkDataSize()` bytes.

### 4.3 Volume index

```
index(lx, y, lz) = y + H * (lx + 16 * lz)
  H  = size_param
  lx, lz ∈ [0,16)
  y     ∈ [0,H)
```

### 4.4 On-disk object before decompression

```
Offset  Size  Type    Field
0       4     i32     origin_x
4       4     i32     origin_z
8       4     u32     flags_or_reserved
12      4     u32     compressed_size
16      *     bytes   LZ4 block (not frame)
```

Total object size written to StorageFile = `compressed_size + 16`.

### 4.5 Save algorithm (`GridData::SaveChunk` @ `0x000b25d0`)

```
size = ChunkDataSize()
comp_len = LZ4_compress(chunk->block_ids, dest+16, size)
dest[0..3]   = origin_x
dest[4..7]   = origin_z
dest[8..11]  = flags
dest[12..15] = comp_len
key = EncodeWorldPos(origin_x, origin_z)
StorageFile::SetObject(key, dest, comp_len+16)
```

### 4.6 Load algorithm (`GridData::LoadChunk` @ `0x000b24b0`)

```
key = EncodeWorldPos(x, z)
bound = LZ4_compressBound(ChunkDataSize()) + 16
ok = StorageFile::GetObject(key, buf, &bound)
if !ok or bound==0: return fail
if buf.origin_x != x or buf.origin_z != z: return fail
LZ4_uncompress(buf+16, chunk->block_ids, ChunkDataSize())
copy origin/flags from header into chunk
return success
```

---

## 5. Per-cell state word (uint16 LE)

```
Bit   Mask     Meaning
0-1   0x0003   facing / direction (0..3)
2     0x0004   secondary flag
3     0x0008   tertiary flag
5     0x0020   occupancy-related          [H]
6-9   0x03C0   lava field (when water clear)
10-12 0x1C00   liquid level 0..7
13    0x2000   water present
6-13  0x3FC0   combined liquid field
```

Canonical source constants written by the Earth generator:

```
water source : 0xE000
lava  source : 0xC3C0
```

`SetLiquidState` merges `(incoming & 0x3FC0)` into the existing state.

Detection sketch:

```
level = (state & 0x1C00) >> 10
if state & 0x2000:        kind = WATER
elif state & 0x03C0:      kind = LAVA
else:                     kind = NONE
```

---

## 6. Trail region (528 bytes)

```
Offset  Size  Source pointer in Chunk
0       256   trail_a  (chunk+0x14)
256     256   trail_b  (chunk+0x18)
512     16    trail_c  (chunk+0x1c)   // 4 × u32
```

Copied from live GridData arrays by `CopyRegionsToChunk`.  
Persisted. Semantics **[U]**.

---

## 7. Runtime-only data (not in save)

- Inventory / item stacks  
- Non-player entities  
- Dynamic lighting maps  
- Transient mesh and fluid-simulation caches  

`EntityPlayer::Save` / `Load` are empty stubs.

---

## 8. Pseudocode — minimal reader

```
def read_exps(path):
    data = open(path, "rb").read()
    assert len(data) % 1024 == 0
    magic, page_size, num_pages = struct.unpack_from("<4sII", data, 0)
    assert magic == b"EXP1" and page_size == 1024
    gh = data[0x1C : 0x1C+108]
    assert gh[0:4] == b"EXPS"
    version, size_param = struct.unpack_from("<II", gh, 8)
    # … parse remaining GameHeader fields …
    H = size_param
    N = H // 16
    expected = N * 12288 + 528

    chunks = {}
    for p in range(1, num_pages):
        page = data[p*1024 : (p+1)*1024]
        next_page, obj_size = struct.unpack_from("<iI", page, 0)
        if next_page == -1 and obj_size >= 16:
            # single-page candidate
            payload = page[8 : 8+obj_size]
            if try_decode_chunk(payload, expected):
                ox, oz = struct.unpack_from("<ii", payload, 0)
                body = lz4_block_decompress(payload[16:], expected)
                chunks[(ox, oz)] = body
        # (multi-page chains require following next_page links)
    return gh, chunks

def try_decode_chunk(payload, expected):
    if len(payload) < 16: return False
    comp_len = struct.unpack_from("<I", payload, 12)[0]
    if 16 + comp_len > len(payload): return False
    try:
        body = lz4_block_decompress(payload[16:16+comp_len], expected)
        return len(body) == expected
    except:
        return False
```

(Full multi-page reconstruction and exact index walk are left to the implementer; the size test above is sufficient for all examined worlds.)

---

## 9. Pseudocode — minimal writer (header + one chunk)

```
def write_header(stream, gh):
    # gh is a 108-byte buffer already filled
    stream.write(b"EXP1")
    stream.write(struct.pack("<IIIIII", 1024, num_pages, 0xFFFFFFFF, index_val, 1024, 108))
    stream.write(gh)
    stream.write(b"\0" * (0x400 - 0x88))

def write_chunk_object(storage, origin_x, origin_z, block_ids, states, trail):
    # block_ids : bytes of length N*4096
    # states    : bytes of length N*8192
    # trail     : bytes of length 528
    raw = block_ids + states + trail
    assert len(raw) == ChunkDataSize()
    comp = lz4_block_compress(raw)
    obj = struct.pack("<iiII", origin_x, origin_z, 0, len(comp)) + comp
    key = EncodeWorldPos(origin_x, origin_z)
    storage.SetObject(key, obj)
```

---

## 10. Constants summary

| Constant | Value |
|----------|-------|
| Page size | 1024 |
| GameHeader size | 108 |
| Chunk horizontal | 16 × 16 |
| Default height | 128 |
| Flying height | 48 |
| Version written | 306 (0x132) |
| Water source state | 0xE000 |
| Lava source state | 0xC3C0 |
| Encode bias | 0x8000 |
| Trail size | 528 |
| LZ4 | block format (no frame header) |

---

## 11. Unexplored / unconfirmed

- Exact binary layout of index nodes walked by `FindElement`.  
- Meaning of trail_a / trail_b / trail_c.  
- Precise semantics of GH fields at +0x34, +0x3C, +0x44.  
- Behaviour of version paths older than 0x115 (no sample files).  
- Whether the original game ever stores non-chunk objects under normal play.

Any implementation that needs bit-exact fidelity must preserve the unknown fields and the trail bytes unchanged.

---

*End of AI Reference.*
