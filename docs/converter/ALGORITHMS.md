# Algorithms

Implementation-backed descriptions. Citations refer to functions in `tools/export_bedrock_old.py` and `tools/exps_reader.py` unless noted.

---

## 1. EXPS chunk recovery

**Location:** `ExpsReader.iter_page_objects`, `iter_chunks`

1. Skip page 0 (EXP1 + GameHeader).
2. For each unvisited page ≥ 1, read `next_page` (i32) and `object_size` (u32).
3. Accept candidate if size in `(0, 200000]` and next pointer is −1 or a valid page.
4. Follow the chain, concatenating `page[8:]` fragments until size is satisfied.
5. For each payload ≥ 16 bytes: parse `(x_s, z_s, f2, csize)` little-endian; LZ4-decompress the following `csize` bytes.
6. Accept as chunk if decompressed length equals `(size_param/16)*12288 + 528`, or any alternate `N*12288+528`.

This is a **recovery scan**, not a walk of the engine’s index tree. All examined sample saves recover complete chunk sets this way.

---

## 2. Volume indexing

**Location:** `exp_index`

Proven layout (Ghidra `CopyRegionsToChunk` / `SetCell` + flat save verification):

```
index = lx + 16 * y + (16 * H) * lz
# lx, lz ∈ [0, 16),  y ∈ [0, H)
```

With `--swap-xz`:

```
index = lz + 16 * y + (16 * H) * lx
```

Bedrock SubChunk cell order used when writing:

```
bi = (lx << 8) | (lz << 4) | ly   # Y-fast within 16³
```

---

## 3. Block ID → Bedrock name + base states

**Location:** `load_blocks_txt`, `_resolve_name_and_states`, `NAME_ALIASES`, `DEFAULT_STATES`

1. Skip header line of `blocks.txt`.
2. For each line: parse leading integer id; extract trailing comment via `_parse_blocks_txt_comment`.
3. Parse annotation parentheticals (e.g. `furnace (lit:true)`, `oak_door (half:upper)`) into state dicts.
4. Apply `NAME_ALIASES` (Java-ish names → Bedrock identifiers: `melon`→`melon_block`, `sugar_cane`→`reeds`, `ice`→`packed_ice`, oak door family → legacy names, etc.).
5. Merge `DEFAULT_STATES` (persistent leaves, default stair/slab/door bits, cardinal defaults for chests/furnaces, etc.).

Unknown ids map to `("stone", {})`. Id 0 is always air.

Optional `--stability` replaces selected names after mapping (`end_rod`→`light_block_14`, birch/dark oak pressure plates → carpets).

---

## 4. Per-cell uint16 state overlay

**Location:** `apply_exps_state`

Bit layout (from decompile + histograms):

| Bits | Role |
|------|------|
| 0–1 | Direction 0..3 (E, N, S, W in EXPS spatial convention) |
| 2 | Secondary (slab top, door/gate open, stairs upside-down, …) |
| 3 | Tertiary (trapdoor open) |
| 5 | Occupancy / content (ignored for export) |
| 6–9 | Lava presence path |
| 10–12 | Liquid level 0..7 (0 = source) |
| 13 | Water presence |
| 14–15 | Runtime / dirty (ignored) |

Mapping is type-specific:

- **Slabs:** bit2 → `minecraft:vertical_half` top/bottom.
- **Stairs:** dir → `weirdo_direction` via `_DIR_TO_WEIRDO`; bit2 → `upside_down_bit`.
- **Doors:** bit2 → `open_bit`; direction tables differ for open vs closed (`_DIR_TO_DOOR_OPEN` / `_DIR_TO_DOOR_CLOSED`).
- **Fence gates:** direction remap + forced open for dirs ≥ 2 in some cases.
- **Trapdoors:** bit2 upside-down, bit3 open; `_DIR_TO_TRAPDOOR`.
- **Beds:** `_DIR_TO_BED`; head/foot from blocks.txt ids.
- **Chest / trapped chest:** cardinal from `_DIR_CARDINAL`.
- **Furnace / observer:** inverted cardinal (`_DIR_CARDINAL_OPP`).
- **Ladder:** integer facing via `_DIR_TO_FACING_INT`.
- **Torches:** special case `(state & 7) == 1` → top; else wall map `_DIR_TO_TORCH`.
- **End rod:** 6-way from `state & 7` via `_END_ROD_FACING`.
- **Vines:** `_DIR_TO_VINE` bitfield.
- **Horizontal logs:** refine `pillar_axis` x/z from direction when annotation already set horizontal.

These tables encode empirical corrections (user feedback on save09 crosses, etc.). They are not pure geometric identity maps.

---

## 5. Liquids

**Location:** `detect_exps_liquid`, `resolve_exps_liquid`, `liquid_block_spec`

- Water: bit 13 (`0x2000`).
- Lava: bits 6–9 (`0x03C0`) without water bit.
- Level: bits 10–12 → Bedrock `liquid_depth` 0..7 (0 = still source).

Resolution:

| EXPS cell | Primary | Secondary |
|-----------|---------|-----------|
| air + fluid | `water`/`lava` or `flowing_*` | none |
| solid + fluid | solid (with orientation states) | fluid layer |
| no fluid | base block | none |

`encode_subchunk` writes storage count 2 when any secondary cell is non-air. Pure fluid cells do not use the secondary layer.

---

## 6. SubChunk v8 encoding

**Location:** `_encode_block_storage`, `encode_subchunk`

1. Palette-deduplicate 4096 `BlockSpec` entries (name + sorted state key).
2. Write 8 bits-per-block indices (raw bytes, padded to 4-byte alignment).
3. Write palette count (u32 LE) + each entry as NBT compound (`name`, `states`, `version=BLOCK_VERSION`) with leading TAG_Compound + zero name length.
4. Header: version byte `8`, storage count `1` or `2`.

Legacy path (`encode_legacy_terrain`): 16×16×128 blocks + data nibbles + sky/block light arrays; PE order `x*2048 + z*128 + y`; height > 128 truncated.

---

## 7. Heightmap and biomes

**Location:** `_chunk_to_pairs`

For modern SubChunks, after building layers, compute a 256-entry heightmap (highest non-air primary or secondary + 1, stored biased by +64 and clamped to 511). Biome array filled with plains (`1`). Written as tag `0x2D` payload: 512 bytes height + 256 bytes biomes.

Also written per chunk: tag `0x2C` = `[40]`, tag `0x36` = i32 `2` (chunk version markers used by clients).

---

## 8. Generator-specific geometry

### Infinite (Earth)

- EXPS Y 0..H−1 written unshifted.
- Missing sections −4..−1 filled with deepslate; section −4 bottom layer bedrock (`deepslate_fill_section`).
- Outside written chunks: **not** filled (client generates).

### Flat / Test

- Sample up to 64 chunks; for each Y, count solid cells; track highest mostly-solid Y as surface (`_sample_flat_surface_y_from_reader`).
- `FlatWorldLayers`: bedrock 1 + dirt `(surface_y+1−2)` + grass 1 so grass top sits at `surface_y` (Bedrock places layers from y=0).

### Old (forced)

- `LimitedWorldWidth/Depth` = next power-of-two chunk count covering GameHeader bounds (16..256).
- `LimitedWorldOrigin` = southwest corner `(min_x, 0, min_z)`.
- Empty cells inside the limited box filled with air SubChunks + empty heightmap/biome.

---

## 9. Player pose

GameHeader floats `[0..6]` at `+0x4C`:

- 0–2 → position XYZ
- 3–4 → pitch, yaw (degrees)
- 5 always 0.0 in samples; 6 unknown

Export:

- Spawn integers = rounded player position (clamped into LimitedWorld box when generator=0).
- `~local_player` and `level.dat` player: position as floats; rotation = `(yaw+180, pitch)` order as Bedrock expects in lists.
- Host permissions elevated to operator in local player NBT; world defaults remain member-oriented.

---

## 10. Streaming and LevelDB batching

**Location:** `export_world`, `_flush_leveldb_pairs`

1. Accumulate hex KV pairs in a Python list.
2. Every `batch_chunks` (default 40) columns: pass the pairs to `LevelDBWriter`, clear list. On close the writer merges sorted runs into non-overlapping tables (level 2, raw zlib blocks).
3. After all chunks + optional air fill + local player: final flush.

This keeps peak RAM dominated by the EXPS file bytes + one batch of encoded SubChunks, not the full world.

---

## 11. Seed

```python
seed = int.from_bytes(bytes(r.field_34)[:8], "little", signed=False) & 0x7FFFFFFFFFFFFFFF
```

`field_34` is a candidate only (hypothesis in format docs); exported for reproducibility, not proven as the engine seed.

Cross-references: [FORMATS.md](FORMATS.md), [API.md](API.md), [LIMITATIONS.md](LIMITATIONS.md).
