# API Reference

Public and internal surfaces used by the converter. Paths are relative to repository root (`artifacts/`).

---

## CLI

### `tools/export_bedrock_old.py`

```
python3 tools/export_bedrock_old.py <exps> [-o OUT] [--name NAME]
    [--max-chunks N] [--batch-chunks N] [--swap-xz] [--legacy]
    [--generator {0,1,2}] [--stability]
```

| Argument | Type | Default | Description |
|----------|------|---------|-------------|
| `exps` | path | required | Input `*.dat` |
| `-o` / `--out` | path | `export/` | Output directory for world folder and `.mcworld` |
| `--name` | str | `EXPS_<stem>` | World folder / LevelName |
| `--max-chunks` | int | none | Cap number of written chunks (debug) |
| `--batch-chunks` | int | 40 | LevelDB flush interval |
| `--swap-xz` | flag | off | Use mirrored horizontal index order |
| `--legacy` | flag | off | Write LegacyTerrain (`0x30`) instead of SubChunk `0x2F` |
| `--generator` | 0/1/2 | auto | Force Old / Infinite / Flat |
| `--stability` | flag | off | Apply stability name remaps |

Entry: `main()` → `export_world(...)`.

### `tools/exps_reader.py`

```
python3 tools/exps_reader.py <path>
    [--list-chunks] [--dump-chunk X Z] [--raw-chunk X Z] [--diagnose X Z]
```

Prints GameHeader summary and optionally lists or dumps chunks.

### `tools/world_ir.py`

```
python3 tools/world_ir.py <path>
```

Loads full `WorldIR` and prints a summary (optional JSON path may exist depending on local `main` implementation).

### `tools/leveldb_writer.py`

```
from leveldb_writer import LevelDBWriter
w = LevelDBWriter(path); w.put(key, value); w.close()
```

Keys and values are `bytes`; a later `put` of the same key replaces an earlier one.

---

## `exps_reader` module

### `lz4_block_decompress(src: bytes, max_size: int = 200000) -> bytes`

Minimal LZ4 block decompress. Raises `ValueError` on bad offset or oversized output.

### `class ChunkData`

Slots: `height`, `n`, `block_ids`, `states`, `trail`, `trail_a`, `trail_b`, `trail_c`, `raw`.

| Method | Description |
|--------|-------------|
| `from_bytes(data, height=None)` | Parse decompressed payload; derive `n` from size formula `N*12288+528` |
| `state_at(index)` | Little-endian `uint16` at cell index |
| `column_ids(lx, lz)` | Legacy helper; note: uses a different index formula than the proven export path |

**Important:** Export uses `exp_index` from `export_bedrock_old.py`, not `column_ids`.

### `encode_world_pos(x: int, z: int) -> int` / `decode_chunk_key(key: int) -> (x, z)`

Block-aligned origin helpers matching engine key encoding.

### `class ExpsReader`

| Attribute / method | Description |
|--------------------|-------------|
| `__init__(data: bytes)` | Validates page alignment; parses outer EXP1 and GameHeader |
| `page(n)` | Raw 1024-byte page |
| `iter_page_objects()` | Yields `(start_page, chain, size, payload)` via recovery scan |
| `iter_chunks()` | Yields `(block_x, block_z, header_tuple, decompressed, start_page)` for objects whose LZ4 size matches chunk formula |
| `decode_chunk(dec)` | → `ChunkData` |
| `summary()` | Human-readable GameHeader summary |

GameHeader-derived fields: `version`, `ctime`, `mtime`, `size_param`, `min_x`, `min_z`, `max_x`, `max_z`, `terrain_type`, `gen_param1`, `gen_param2`, `field_34`, `field_3c`, `field_44`, `floats_4c` (7 floats), `raw_header`.

Constants: `PAGE = 1024`, `TERRAIN = {0: "Test/Flying", 1: "Flat", 2: "Earth"}`.

---

## `export_bedrock_old` module

### Types

```python
BlockSpec = tuple[str, dict]  # (bedrock_name, states dict of tags from tools/nbt.py or plain values)
```

### Block mapping

| Function | Description |
|----------|-------------|
| `load_blocks_txt(path) -> dict[int, BlockSpec]` | Parse `blocks.txt`; id 0 → air |
| `apply_stability_remaps(mapping) -> dict` | Copy with `STABILITY_REMAPS` applied |
| `exp_to_block(mapping, exp_id) -> BlockSpec` | Lookup; unknown → stone |
| `exp_to_name(mapping, exp_id) -> str` | Name-only helper |

Related data: `NAME_ALIASES`, `DEFAULT_STATES`, `STABILITY_REMAPS`, `NAME_TO_PE` (LegacyTerrain numeric IDs).

### State and liquids

| Function | Description |
|----------|-------------|
| `detect_exps_liquid(state: int) -> (kind|None, level)` | Water bit 13 / lava bits 6–9; level bits 10–12 |
| `liquid_block_spec(kind, level) -> BlockSpec` | `water`/`lava` or `flowing_*` + `liquid_depth` |
| `resolve_exps_liquid(spec, state) -> (primary, secondary|None)` | Air+fluid → primary fluid; solid+fluid → dual layer |
| `apply_exps_state(spec, state) -> BlockSpec` | Overlay direction / half / open / facing onto base spec |

Direction maps (module-level tuples): `_DIR_CARDINAL`, `_DIR_TO_WEIRDO`, `_DIR_TO_DOOR_*`, `_DIR_TO_GATE`, `_DIR_TO_TRAPDOOR`, `_DIR_TO_BED`, `_DIR_TO_FACING_INT`, `_DIR_TO_TORCH`, `_DIR_TO_VINE`, `_END_ROD_FACING`.

Liquid masks: `EXPS_LIQUID_WATER_BIT = 0x2000`, `EXPS_LIQUID_LAVA_BITS = 0x03C0`, `EXPS_LIQUID_LEVEL_MASK = 0x1C00`.

### Indexing and encoding

| Function | Description |
|----------|-------------|
| `exp_index(lx, y, lz, H, *, swap_xz=False) -> int` | Proven volume index |
| `_encode_block_storage(blocks_16) -> bytes` | One storage: 8 bpp indices + palette NBT |
| `encode_subchunk(blocks_16, liquid_16=None) -> bytes` | SubChunk version 8; 1 or 2 storages |
| `encode_legacy_terrain(...) -> bytes` | Classic 83200-byte `0x30` payload |
| `chunk_blocks_from_exps(...) -> dict[sy, (primary, secondary)]` | Build section layers from EXPS volume |
| `chunk_key(cx, cz, tag, sub=None) -> bytes` | Bedrock LevelDB key |

### Level / player / export

| Function | Description |
|----------|-------------|
| `write_level_dat(path, *, name, seed, spawn, player_pos, player_rot, limited_*, origin, generator, flat_layers)` | Write little-endian `level.dat` |
| `_build_local_player_nbt(pos, rot) -> bytes` | `~local_player` compound |
| `_flush_leveldb_pairs(db, pairs)` | Hand hex pairs to `LevelDBWriter` |
| `_chunk_to_pairs(...)` | One column → list of hex KV dicts |
| `_sample_flat_surface_y_from_reader(...)` | Stream sample chunks; estimate ground Y |
| `flat_layers_json(surface_y) -> str` | `FlatWorldLayers` string |
| `deepslate_fill_section(sy) -> list[BlockSpec]` | Fill for Infinite under-world |
| `export_world(exps_path, out_dir, **options) -> Path` | Full pipeline; returns `.mcworld` path |
| `main()` | argparse entry |

`export_world` keyword options: `world_name`, `max_chunks`, `blocks_txt`, `swap_xz`, `use_legacy`, `force_generator`, `batch_chunks`, `stability`.

---

## `world_ir` module

| Type | Role |
|------|------|
| `ChunkIR` | One chunk: origins, height, binary volumes, trails, `index_order` |
| `PlayerIR` | Seven floats from GameHeader |
| `WorldIR` | Full world; `from_exps(path)` factory; `summary()`, `to_jsonable()` |

`WorldIR.from_exps` walks all chunks into a dict keyed by `(cx, cz)`. Not used by the default streaming exporter.

---

## External contracts

- **nbtlib**: little-endian compounds for `level.dat`, palette entries, player.
- **Node `@jsprismarine/leveldb`**: `Database.open`, `WriteBatch`, `put`, `write`, `flush`, `close`.
- **blocks.txt**: whitespace-separated; converter uses first integer field and trailing comment after the fixed columns.

For algorithm details of these APIs, see [ALGORITHMS.md](ALGORITHMS.md). For on-disk tags, see [FORMATS.md](FORMATS.md).
