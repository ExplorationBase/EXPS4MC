# Exploration World Intermediate Representation (World IR)

Цель IR — полное, независимое от Minecraft представление мира Exploration, пригодное для последующего экспорта.

Все неизвестные поля сохраняются в raw-виде.

---

## 1. Источники данных

| Компонент | Источник в EXPS | Статус |
|-----------|-----------------|--------|
| Границы, генератор, timestamps | GameHeader (StorageFile header object, 108 bytes) | **proven** |
| Размер по высоте (`size_param`) | GameHeader+0x14 | **proven** |
| Чанки (блоки, states, trail) | StorageFile objects, key=`EncodeWorldPos` | **proven** |
| Позиция / ориентация игрока | GameHeader floats @ +0x4C | **high confidence** |
| Seed (кандидат) | GameHeader+0x34 (8 bytes) | **hypothesis** (одинаков у save45/46) |
| EntityPlayer::Save/Load | пустые stub (nop+ret) @ 0x598a0 / 0x59890 | **proven empty** (инвентаря/сущностей в игре нет) |

---

## 2. Структура IR

```
WorldIR
├── meta
│   ├── version            # GH+0x08 (u32), observed 306
│   ├── created_unix       # GH+0x0C
│   ├── modified_unix      # GH+0x10
│   ├── raw_header         # full 108-byte GameHeader
│   └── raw_exp1           # full EXP1 outer header (28 bytes)
│
├── bounds
│   ├── min_x, min_z       # GH+0x18, +0x1C (i32)
│   ├── max_x, max_z       # GH+0x20, +0x24 (i32)
│   ├── height             # size_param = GH+0x14 (= N*16)
│   └── size_param         # same as height (proven)
│
├── generator
│   ├── terrain_type       # 0=Test/Flying, 1=Flat, 2=Earth
│   ├── param1, param2     # float @ GH+0x2C, +0x30
│   └── seed_raw           # 8 bytes @ GH+0x34 (uninterpreted)
│
├── player                 # high-confidence mapping of GH floats
│   ├── x, y, z            # floats[0..2] @ GH+0x4C
│   ├── pitch, yaw         # floats[3..4] (degrees; axis names provisional)
│   ├── float5             # always 0.0 in examined saves
│   ├── float6             # unknown (time-of-day candidate?)
│   └── raw_floats         # all 7 floats preserved
│
├── chunks: dict[(cx,cz) → ChunkIR]
│
└── unknown_objects: list  # any StorageFile payload not decoded as chunk
```

### ChunkIR

```
ChunkIR
├── origin_x, origin_z     # block-aligned, multiple of 16 (from object header)
├── height                 # H = size_param
├── n                      # H/16
├── block_ids              # bytes, length N*4096 = 16*16*H
├── states                 # bytes, length N*8192 (uint16 LE each)
├── trail_a, trail_b       # 256 bytes each
├── trail_c                # 16 bytes
├── raw_decompressed       # full LZ4 output
└── index_order            # "x_fast_y_mid_z_outer" (proven)
```

**Индексация (proven from Ghidra decompile of CopyRegionsToChunk / SetCell + flat/Earth verification):**

```
index = lx + 16 * y + (16 * H) * lz
  lx, lz ∈ [0, 16),  y ∈ [0, H)
```

CopyRegionsToChunk copies 16-byte runs along the unit-stride axis (X), successive for each Y, then Z-strips. On flat save03 every horizontal layer is constant *only* under this layout (Y-fast produced mixed layers / vertical slabs).

---

## 3. GameHeader layout (108 bytes, magic "EXPS")

| Offset | Size | Type | Field | Confidence |
|--------|------|------|-------|------------|
| 0x00 | 4 | char[4] | "EXPS" | proven |
| 0x04 | 4 | u32 | unknown (often 0) | unknown |
| 0x08 | 4 | u32 | version (306) | proven |
| 0x0C | 4 | u32 | created (unix) | proven |
| 0x10 | 4 | u32 | modified (unix) | proven |
| 0x14 | 4 | u32 | size_param = world height | proven |
| 0x18 | 4 | i32 | min_x | proven |
| 0x1C | 4 | i32 | min_z | proven |
| 0x20 | 4 | i32 | max_x | proven |
| 0x24 | 4 | i32 | max_z | proven |
| 0x28 | 4 | u32 | terrain_type | proven |
| 0x2C | 4 | f32 | gen_param1 | proven |
| 0x30 | 4 | f32 | gen_param2 | proven |
| 0x34 | 8 | raw | seed candidate | hypothesis |
| 0x3C | 8 | raw | unknown | unknown |
| 0x44 | 8 | raw | unknown | unknown |
| 0x4C | 4 | f32 | player X | high |
| 0x50 | 4 | f32 | player Y | high |
| 0x54 | 4 | f32 | player Z | high |
| 0x58 | 4 | f32 | pitch? | medium |
| 0x5C | 4 | f32 | yaw? | medium |
| 0x60 | 4 | f32 | 0.0 always | observed |
| 0x64 | 4 | f32 | unknown | unknown |
| 0x68 | 4 | raw | padding/unknown | unknown |

Player mapping: Y always ends with `.5` (eye height). Positions lie inside bounds. save45/46 share identical bytes at +0x34.

---

## 4. ChunkData (after LZ4)

See `SAVE_FORMAT.md` §6–8.

```
ChunkDataSize = N * 12288 + 528
N = size_param / 16
```

| Section | Size | Content |
|---------|------|---------|
| block_ids | N×4096 | uint8 |
| states | N×8192 | uint16 LE |
| trail | 528 | 256+256+16, persisted from world side-arrays |

### State bits

| Mask | Bits | Role | Confidence |
|------|------|------|------------|
| `0x0020` | 5 | content-related; **stored** in saves | observed |
| `0x03C0` | 6–9 | nibble field in SetCell | code |
| `0x2000` | 13 | SetCell compare | code (likely runtime) |
| `0x4000` | 14 | occupancy hierarchy | code (likely runtime) |
| `0xC000` | 14–15 | dirty/notify in CopyRegions (`and ch,0xc0`) | code |

**Note:** `0x00C0` (bits 6–7) ≠ `0xC000` (bits 14–15). Documentation must not conflate them.

### Trail

Persisted (`CopyRegionsToChunk` copies from `GridData+0x68 / +0x70`). Semantics **unknown**. Values often height-like (~63–72 on Earth) but do not match per-column max non-air under tested XZ orders.

---

## 5. Outside chunks

| Data | Finding |
|------|---------|
| Player pos/rot | GameHeader floats only path found; EntityPlayer::Save is empty stub |
| Inventory | No symbols named Inventory; not found as StorageFile object |
| Entities | EntityPlayer Save/Load empty; other entities may be scene-only / not in .dat |
| Time of day | `Game::UpdateTimeOfDay` exists; storage location not identified in EXPS |
| Non-chunk StorageFile keys | Index pages list EncodeWorldPos keys; no stable secondary keyspace proven yet |

IR must keep `unknown_objects` and full `raw_header` so future work can attach these without format breakage.

---

## 6. Implementation plan (no Minecraft export yet)

1. `WorldIR.from_exps(path)` using existing `ExpsReader`
2. Populate meta / bounds / generator / player from GameHeader
3. Decode every recovered chunk into `ChunkIR`
4. Preserve `raw_header`, `raw_decompressed`, trail bytes
5. Serialize IR to JSON/msgpack for inspection (optional later)

Validation targets: all eight `save*.dat` files must load without loss of known fields.
'''


---

## 7. Bounded audit results (2026-11-02)

### Integrity of `world_ir.py` on all 8 saves

| File | Chunks | IDs | States | Trail | Header | Player | Seed | Result |
|------|--------|-----|--------|-------|--------|--------|------|--------|
| save00 | 244 | 244 | 244 | 244 | OK | OK | OK | **PASS** |
| save01 | 206 | 206 | 206 | 206 | OK | OK | OK | **PASS** |
| save02 | 16 | 16 | 16 | 16 | OK | OK | OK | **PASS** |
| save03 | 64 | 64 | 64 | 64 | OK | OK | OK | **PASS** |
| save04 | 152 | 152 | 152 | 152 | OK | OK | OK | **PASS** |
| save05 | 100 | 100 | 100 | 100 | OK | OK | OK | **PASS** |
| save45 | 2192 | 2192 | 2192 | 2192 | OK | OK | OK | **PASS** |
| save46 | 2268 | 2268 | 2268 | 2268 | OK | OK | OK | **PASS** |

Checks: chunk count match, block_ids/states/trail byte-identical to decompressed payload, `raw_header` == file GH, seed_raw == GH+0x34, player floats == GH+0x4C.., bounds/height match.

### Player pose used on load (proven)

`Game::SpawnPlayer` @ `0x0006a3e0` copies into the spawned entity:

```
entity+0x18 = Game+0x4C  // X
entity+0x1c = Game+0x50  // Y
entity+0x20 = Game+0x54  // Z
entity+0xc0 = Game+0x58  // pitch
entity+0xc4 = Game+0x5C  // yaw
```

These Game fields are populated from GameHeader during load (same offsets in the 108-byte header object). **Confirmed used on load.**

### Seed candidate

GH+0x34 (8 bytes) identical for save45 and save46 (same world, different sessions): `5d4432e72942fb49`. Loaded by LoadGameHeader; **consumer for terrain generation not traced** — keep as raw.

### Out of scope (per product design)

- Inventory (does not exist in Exploration)
- Entities / mobs (do not exist as saved objects)

### Remaining unknowns (non-blocking for block export)

| Field | Notes |
|-------|-------|
| GH+0x04 | u32, often 0 |
| GH+0x3C, +0x44 | 8-byte fields, unknown |
| GH+0x60 | float, always 0.0 in samples |
| GH+0x64 | float, varies (not player axis) |
| trail_a/b/c semantics | persisted; not heightmap under tested orders |
| State bits 6–15 full map | bit 5 stored; others mostly runtime |
| Chunk X vs Z column order | Y-fast proven; lx/lz order assumed |

All unknowns are retained as raw bytes in IR and do not block Bedrock Old block+pose export.
