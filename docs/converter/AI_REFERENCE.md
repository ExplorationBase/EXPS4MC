# Converter — AI Agent Reference

Dense, self-contained brief for agents maintaining or extending the Exploration → Bedrock converter. Prefer this file for orientation; follow links only when deeper detail is required.

**Truth rule:** Trust source code over comments/README when they disagree. Do not invent APIs or claim unfinished features.

---

## 1. What this project is

- **In:** Exploration `saveNN.dat` (EXP1 page store + EXPS GameHeader + LZ4 chunk objects).
- **Out:** Bedrock world folder + `.mcworld` (SubChunk v8 LevelDB by default).
- **Main entry:** `tools/export_bedrock_old.py` → `export_world()` / CLI `main()`.
- **Input format docs (do not rewrite):** `docs/exploration_save_format/` (`HUMAN_REFERENCE.md`, `AI_REFERENCE.md`).

Not a bidirectional converter. No entities/inventory (none in saves). No Java export.

---

## 2. File map (converter-critical)

| Path | Role |
|------|------|
| `tools/export_bedrock_old.py` | Mapping, state/liquids, encoders, streaming export, CLI (~1730 lines) |
| `tools/exps_reader.py` | EXP1 parse, page-chain recovery, LZ4, `ChunkData` |
| `tools/world_ir.py` | Optional full IR (`WorldIR.from_exps`); not on hot path |
| `tools/leveldb_writer.py` | Pure-Python LevelDB writer (tables, MANIFEST, CURRENT) |
| `tools/nbt.py` | Minimal little-endian NBT writer |
| `blocks.txt` | EXPS id → name/annotation table |
| `docs/converter/*` | This documentation set |

---

## 3. Pipeline (streaming — authoritative)

```
read EXPS bytes → ExpsReader
load blocks.txt → mapping (+ optional stability)
choose Generator from terrain_type or --generator
[Flat] sample surface Y → FlatWorldLayers; re-open reader
write level.dat + levelname.txt
for each iter_chunks():
  ChunkData → _chunk_to_pairs → accumulate KV
  every batch_chunks: hand pairs to LevelDBWriter (sorted runs, merged on close)
[Old] fill empty LimitedWorld columns with air
write ~local_player; final flush
write exps_export_meta.json; zip .mcworld
```

Constants: `LEVELDB_BATCH_CHUNKS = 40`, `BLOCK_VERSION = 17959425`.

---

## 4. Proven geometry

```text
EXPS index:  lx + 16*y + (16*H)*lz     # default
             lz + 16*y + (16*H)*lx     # --swap-xz
Bedrock bi:  (lx<<8)|(lz<<4)|ly
Chunk size:  N*12288 + 528, H = N*16 = size_param
```

Function: `exp_index`. Do not use `ChunkData.column_ids` for export (different formula).

---

## 5. Generator mapping

| EXPS terrain_type | Default Bedrock Generator | Notes |
|-------------------|---------------------------|-------|
| 2 Earth | 1 Infinite | Deepslate fill sections −4..−1; no outer air fill |
| 1 Flat / 0 Test | 2 Flat | Measured surface → FlatWorldLayers from y=0 |
| force `--generator 0` | 0 Old | LimitedWorld power-of-two box; SW origin; air-fill empty cells |

---

## 6. State bits (export-relevant)

```
bits 0–1  direction
bit  2    secondary (slab top / open / upside-down …)
bit  3    trapdoor open
bit  5    occupancy (ignore)
bits 6–9  lava presence
bits 10–12 liquid level 0..7
bit  13   water presence
bits 14–15 runtime (ignore)
```

Functions: `apply_exps_state`, `detect_exps_liquid`, `resolve_exps_liquid`.

Liquids: air+fluid → primary fluid; solid+fluid → primary solid + secondary fluid storage. `encode_subchunk` uses storage_count 2 when needed.

Direction tables are empirical; see module-level `_DIR_*` tuples before changing facings.

---

## 7. LevelDB tags written

| Key | Content |
|-----|---------|
| `0x2F` + sectionY | SubChunk v8 |
| `0x30` | LegacyTerrain if `--legacy` |
| `0x2D` | heightmap + plains biomes |
| `0x2C` | `40` |
| `0x36` | i32 `2` |
| `~local_player` | player NBT |

Key bytes: `<ii` cx,cz + tag [+ `<b` sub].

---

## 8. CLI flags (do not invent others)

```
exps, -o/--out, --name, --max-chunks, --batch-chunks,
--swap-xz, --legacy, --generator {0,1,2}, --stability
```

Always-on: ice → packed_ice. Stability optional: end_rod → light_block_14; birch/dark_oak pressure plates → carpets.

---

## 9. Dependencies

- Python: stdlib only (Pillow optional for the world icon).
- Node is used only by `tests/oracle/` to verify written databases.
- No plyvel/amulet in current path.

---

## 10. Safe extension points

1. **New blocks:** `blocks.txt` comments + `NAME_ALIASES` / `DEFAULT_STATES`.
2. **New orientations:** branch in `apply_exps_state` + table; verify on `save09`-class samples.
3. **Generator policy:** `export_world` auto branch + `_chunk_to_pairs` / air-fill.
4. **Do not** load full `WorldIR` in export hot path.
5. **Do not** claim trail→lighting mapping without new evidence.

---

## 11. Known limits (short)

- Page-chain recovery ≠ full index tree.
- No entities/biomes/lighting export.
- Flat surface heuristic can mis-read multi-level flats.
- Seed from `field_34` is hypothesis.
- Monolithic exporter; no automated test suite.
- Full EXPS file held in RAM; streaming is for decode/write batches.

Details: `LIMITATIONS.md`.

---

## 12. Related docs (converter set)

| File | Use when |
|------|----------|
| `README.md` | Install, quick start, capability list |
| `ARCHITECTURE.md` | Component roles, data flow |
| `API.md` | Function/CLI contracts |
| `ALGORITHMS.md` | Index, state, liquid, encode, stream |
| `FORMATS.md` | level.dat / LevelDB / SubChunk shapes |
| `DEVELOPMENT.md` | How to run, debug, extend |
| `LIMITATIONS.md` | Gaps and debt |

Input format: `../exploration_save_format/AI_REFERENCE.md`.

---

## 13. Verification checklist after changes

1. Flat sample: surface Y and layers match grass top.
2. Orientation sample: doors/stairs/furnaces/ladders facing expected.
3. Liquid sample: source + flowing + waterlogged solid.
4. Earth sample: streams without OOM; deepslate under y=0.
5. Meta JSON reflects flags (`swap_xz`, generator, stability).
6. Client opens `.mcworld` without storage error.

---

## 14. Unresearched / do not assume

- Full official index-tree semantics and free-list.
- Exact meaning of trail_a/b/c and GH fields marked unknown in format docs.
- Whether all EXPS block variants appear in `blocks.txt` for every game version.
- Behavior on corrupted or partial page chains beyond current discard logic.
- Multiplayer permission edge cases beyond creative host defaults.

Preserve raw bytes for unknown fields; do not invent semantics.
