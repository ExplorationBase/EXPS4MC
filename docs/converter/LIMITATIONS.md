# Limitations, Known Issues, and Technical Debt

Distinction: **implemented** vs **not implemented** vs **hypothesis**.

---

## Explicit non-features

| Item | Status |
|------|--------|
| Entities / mobs | Kiloblocks 2.0 sources persist only player position, rotation and flying flag |
| Inventory / chest contents | Not persisted in examined saves |
| Biome variety | Always plains (id 1) |
| Lighting maps | Not exported; client recalculates (trail semantics unknown) |
| Java Edition export | Out of scope |
| Writing EXPS files | Read-only converter |
| Full StorageFile index tree | Implemented (B+tree); page scan is only a fallback for a damaged index |

---

## Input recovery limits

- Chunks are read through the B+tree index; the page-chain scan is used only if the index is unreadable.
- A leftover `<save>-journal` is applied in memory. Only the `KBJ1` format (Kiloblocks reconstruction) is known; others are reported and ignored.
- The 528 trailing bytes are sun height maps (2 x 256) and a 4x4 max-height map; Bedrock recalculates light, so they are not exported.

---

## Unvisited chunks

- The game stores only visited chunks. `--fill-unvisited` regenerates the rest with the Kilopenblocks and/or Kiloblocks generator.
- Helpers are compared with stored chunks first; one is not used if the median share of columns with matching ground height is below 80%.

---

## Mapping limits

- EXPS `uint16` state is only partially mapped. Occupancy/dirty bits ignored by design. Unhandled block types keep base states from `blocks.txt` / defaults only.
- Some orientation tables are empirical (user feedback), not pure engine matrices. Residual facing errors may remain for rare block/state combinations.
- `NAME_TO_PE` for LegacyTerrain is a limited subset; unmapped names become stone.
- Ice is **always** exported as packed ice (melt prevention). This is intentional, not a bug, but diverges from vanilla ice behavior.
- `--stability` swaps end rods and some pressure plates for less disruptive substitutes; default mapping keeps the named blocks.

---

## Geometry / generator

- EXPS height is used as-is (typically 128). Modern Infinite worlds get deepslate fill −64..−1; nothing is written above EXPS max Y.
- Flat surface detection samples a limited number of chunks and uses a simple solid-count heuristic; unusual flat worlds (holes, multi-level builds) may mis-estimate surface Y.
- LimitedWorld size is derived from GameHeader bounds rounded up to power-of-two chunk counts, not from the tight bounding box of written chunks. Earth saves forced to Old may therefore allocate a large empty box.
- `--swap-xz` is a global mirror; it does not fix local per-chunk anomalies.

---

## Output / client

- Dual-layer liquids require a modern Bedrock client. Very old clients should use `--legacy` (no dual-layer liquids in that path).
- LevelDB is produced solely via `@jsprismarine/leveldb`. Alternate backends are not selectable in the current code.
- Permissions / multiplayer flags are set for creative host play; they may not match every desired realm configuration.
- Seed at header 0x34 is the game's generator seed; Bedrock generates different terrain from it.

---

## Performance / resources

- Entire EXPS file is loaded into RAM as `bytes`. Streaming applies to **decoded chunk processing and LevelDB writes**, not to memory-mapping the source file.
- Default batch size 40 is a practical tradeoff; reduce `--batch-chunks` on very tight hosts if needed.
- Full `WorldIR` loads all chunks into Python objects; avoid for multi-thousand-chunk Earth saves.

---

## Technical debt

1. **Monolithic exporter** — mapping tables, encoders, and orchestration share one file; harder to unit-test in isolation.
2. **No automated test suite** — regression relies on manual in-game checks and sample re-exports.
3. **Direction table complexity** — multiple parallel remap tables without a single documented derivation from engine code; future changes risk breaking prior fixes.
4. **WorldIR index_order comment vs export** — IR default string matches proven order; some older comments in reader helpers still mention alternate layouts — trust `exp_index` and format docs.
5. **Trail unused** — 528 trailing bytes per chunk stored but unused; if lighting or occlusion data lives there, it is currently lost.
6. **Duplicate surface-measure code** — `measure_flat_surface_y` (IR-oriented) and `_sample_flat_surface_y_from_reader` (streaming) coexist.
7. **LegacyTerrain state** — modern path applies rich states; legacy path is primarily numeric IDs and does not carry dual-layer fluids.

---

## Documentation gaps (this set)

- Not every private helper in `export_bedrock_old.py` is enumerated line-by-line in [API.md](API.md); focus is on behavioral contracts.
- Exact NBT shape of `_build_local_player_nbt` is summarized, not dumped field-by-field; read the function for authoritative keys.
- Ghidra addresses in older notes (`EXPORT_BEDROCK_OLD.md`) are historical anchors; prefer current code + [`../exploration_save_format/`](../exploration_save_format/) for format truth.

When fixing issues, update this file and the relevant algorithm/format sections so status stays honest.
