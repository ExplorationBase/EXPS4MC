# Development Guide

## Environment

- Python 3.10+ (type hints and `list[str]` style used throughout).
- `pip install nbtlib`
- Node.js 18+ (or any version able to run the vendored ES module).
- Vendored LevelDB: `tools/node_modules/@jsprismarine/leveldb` (do not delete).

Repository root for commands below: `artifacts/`.

Artifacts filesystem may be `noexec`; run interpreters explicitly (`python3`, `node`) rather than relying on executable bits.

RE tools (Rizin, JADX, etc.) are documented in `README_RE.md` and `setup_re_tools.sh`; they are not required to run the converter.

---

## Running

```bash
# Convert
python3 tools/export_bedrock_old.py save03.dat -o export --name EXPS_save03

# Reader diagnostics
python3 tools/exps_reader.py save03.dat --list-chunks
python3 tools/exps_reader.py save03.dat --diagnose 0 0

# Full IR (small worlds only)
python3 tools/world_ir.py save03.dat
```

Import sibling modules without install:

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path("tools").resolve()))
from exps_reader import ExpsReader
```

The exporter already inserts its own directory on `sys.path`.

---

## Extending block mapping

1. Edit `blocks.txt` comment field for new EXPS ids or renames.
2. Add Bedrock identifier fixes to `NAME_ALIASES` in `export_bedrock_old.py` if the natural name is wrong for Bedrock.
3. Add required default states to `DEFAULT_STATES` so the client does not rewrite blocks on load.
4. If a block needs direction/open/half from the EXPS `uint16`, extend `apply_exps_state` with a typed branch and, if needed, a new direction table.
5. Prefer empirical checks on real saves (`save09` for orientations, liquid-heavy saves for water/lava) over pure theory.

Stability-only substitutions belong in `STABILITY_REMAPS`, not the default map.

---

## Extending state / liquid handling

- Liquid detection is centralized in `detect_exps_liquid` / `resolve_exps_liquid`. New fluid types would need engine evidence for additional bits.
- Secondary storage is already generic: any non-air secondary cell triggers a second palette storage.
- Orientation tables are the main source of “looks wrong in game” bugs; document the empirical rationale in comments when changing them.

---

## Debugging geometry

1. Export with `--max-chunks 4` for a tiny world.
2. Compare `exps_export_meta.json` (`exps_index`, generator, surface Y).
3. If the map is mirrored, re-export with `--swap-xz`.
4. For Flat: verify `flat_surface_y` matches in-game grass height.
5. For Infinite: check deepslate under y=0 and bedrock at −64.
6. Optional: `tools/diag_bedrock_axes.py` for isolated axis experiments.

Reader-side:

```bash
python3 tools/exps_reader.py saveXX.dat --dump-chunk X Z
python3 tools/exps_reader.py saveXX.dat --raw-chunk X Z   # writes chunk_X_Z.bin
```

---

## LevelDB issues

Flush path: Python writes temp JSON → `node tools/mcpe_leveldb_write.mjs <db> <json>`.

If Node fails:

- Confirm `tools/node_modules/@jsprismarine/leveldb/dist/index.es.js` exists.
- Run the writer manually with a minimal pairs file.
- Inspect subprocess stderr (propagated by `subprocess.check_call`).

Do not assume `plyvel` or `amulet-leveldb` are wired in; the current code path is Node-only.

---

## Adding a new generator policy

Logic lives in `export_world` (auto map from `terrain_type`) and branches in `_chunk_to_pairs` / air-fill. When adding behavior:

1. Keep auto-mapping documented in the module docstring and [README.md](README.md).
2. Ensure `write_level_dat` receives coherent LimitedWorld / FlatWorldLayers / origin values.
3. Update `exps_export_meta.json` fields so exports remain self-describing.

---

## Testing practice (current project)

There is no formal unit-test suite in-tree. Validation has been:

- Round-trip visual checks in Bedrock clients on sample saves (`save00`–`save09`, `save45`/`46`).
- Histogram / slice checks for indexing (flat layers constant only under the proven index).
- User feedback loops on orientation (doors, stairs, furnaces, vines) encoded into direction tables.

When changing core algorithms, re-export at least one Flat, one orientation-rich, and one Earth sample and compare.

---

## Code organization notes

- `export_bedrock_old.py` is intentionally monolithic (~1.7k lines). Splitting is possible but not required for correctness.
- Avoid loading full `WorldIR` in the hot path.
- Keep format-of-record notes in `docs/exploration_save_format/`; converter docs should link, not copy.

Related: [ARCHITECTURE.md](ARCHITECTURE.md), [LIMITATIONS.md](LIMITATIONS.md).
