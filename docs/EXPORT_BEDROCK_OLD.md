# Exploration → Bedrock Old exporter (decompile-based)

**Last update:** 2026-11-05  
**Source of truth:** `libExploration.so` functions listed below.

## What changed vs previous export

Previous geometry problems came from:

1. **LimitedWorldOrigin** was set to the *centre* of bounds; Old worlds require the **southwest corner** (GameHeader `min_x` / `min_z`).
2. Chunk placement uses `origin_x/z` from `EncodeWorldPos` keys.
2b. **LimitedWorld** size is derived from the *actual written chunk bounding box* (power-of-two 16/32/64/…), not the theoretical GameHeader ±512. Earth saves only store explored regions; using full GH bounds made the client fill the rest with vanilla terrain.
3. EXPS volume index (Ghidra decompile of CopyRegionsToChunk/SetCell + flat/Earth verification):
   ```
   index = lx + 16 * y + (16 * H) * lz   # X-fast, Y mid, Z outer
   ```
   Previous Y-fast assumption was wrong (produced vertical slabs). If a world still looks mirrored, pass `--swap-xz`.
4. `Generator = 0` (Old) + proper `LimitedWorldWidth/Depth` in **chunks**.
5. Optional classic **LegacyTerrain** (`--legacy`, tag `0x30`) for maximum Old compatibility.

## Decompile anchors

| Function | Address | Role |
|----------|---------|------|
| `GridData::EncodeWorldPos` | 0xa0dc0 | key = `((cx+0x8000)<<16) \| (cz+0x8000)` |
| `GridData::DecodeWorldPos` | 0xa0df0 | inverse |
| `GridData::ChunkDataSize` | 0xa0e20 | `N*4096 + N*8192 + 528` |
| `GridData::CopyRegionsToChunk` | 0xa13a0 | 16-byte runs along X, successive Y → X-fast Y-mid Z-outer |
| `Game::SaveGameHeader` | 0x6aa30 | 108-byte EXPS header |

## Usage

```bash
# Modern SubChunk (0x2F) — default
python3 tools/export_bedrock_old.py save03.dat -o export --name EXPS_save03

# Classic LegacyTerrain (0x30) for strict Old
python3 tools/export_bedrock_old.py save03.dat -o export --name EXPS_save03_legacy --legacy

# If axes look swapped / mirrored
python3 tools/export_bedrock_old.py save00.dat -o export --swap-xz
```

Produces:

- `export/<name>/` — world folder
- `export/<name>.mcworld` — zip for import

## What to verify in-game

1. Import `.mcworld`, Creative, coordinates on.
2. Spawn should be near the exported player position.
3. Flat `save03`: layers around y≈0–63, world extent roughly ±64.
4. If the whole map is rotated/mirrored → re-export with `--swap-xz`.
5. If terrain is empty on an older client → try `--legacy`.

## Known remaining limits

- States (uint16) are not mapped to PE data bits (only static name→id).
- Lighting left at full sky / zero block; game recalculates.
- No biomes beyond plains, no entities (none exist in Exploration).
- `plyvel` with `compression=None` is used; some Bedrock builds prefer Mojang zlib LevelDB (`amulet-leveldb`). If the world appears in the list but fails to open with a storage error, install `amulet-leveldb` and switch the DB backend.
