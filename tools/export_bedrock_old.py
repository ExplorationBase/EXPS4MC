#!/usr/bin/env python3
"""
Exploration EXPS → Minecraft Bedrock converter.

Based on decompiled logic from libExploration.so (x86):
  - GridData::EncodeWorldPos / DecodeWorldPos  (@0xa0dc0 / @0xa0df0)
  - GridData::ChunkDataSize                    (@0xa0e20)
  - GridData::NewChunk / CopyRegionsToChunk    (@0xa0e40 / @0xa13a0)
  - Game::SaveGameHeader / LoadGameHeader      (@0x6aa30 / @0x6a550)
  - Stream::SerializeCompressed + LZ4

Generator mapping (auto from EXPS terrain_type):
  Earth (2) → Infinite (1)  — modern level.dat, World Update popup, height -64..320
  Flat  (1) → Flat     (2)  — FlatWorldLayers thickness matched to EXPS surface
  Shore (3) → Infinite (1)
  Test  (0) → Flat     (2)  — same as Flat (thickness matched to EXPS surface)

level.dat always uses baseGameVersion/InventoryVersion 1.21.50 so the client
does NOT enter 1.16-style compatibility mode; it offers the normal World Update.

Geometry (proven from Ghidra decompile of libExplorationLite + flat/Earth saves):

  index = lx + 16 * y + (16 * H) * lz     # X-fast, Y mid, Z outer
  --swap-xz → lz + 16 * y + (16 * H) * lx

Usage:
  python3 tools/export_bedrock_old.py save00.dat -o export --name EXPS_save00
  python3 tools/export_bedrock_old.py save45.dat -o export --name EXPS_save45
  python3 tools/export_bedrock_old.py save00.dat -o export --generator 0   # force Old

Chunks are streamed and LevelDB is written in batches (default 40 chunks),
so large Earth saves (~2000+ chunks) fit in ~1 GB RAM.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
from typing import Callable
import sys
import tempfile
import time
import zipfile
from io import BytesIO
from pathlib import Path

import nbt as nbtlib
from nbt import Byte, Int, Long, Float, Double, String, List, Compound
from leveldb_writer import LevelDBWriter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exps_reader import ExpsReader, ChunkData, TERRAIN, load_save
import terrain_fill
import build_terraingen
from world_ir import WorldIR  # kept for optional full-load / diagnostics

# ---------------------------------------------------------------------------
# Block mapping (EXPS id → Bedrock name + states)
# ---------------------------------------------------------------------------
#
# EXPS encodes many variants as separate block IDs; annotations live in the
# trailing comment of blocks.txt, e.g. "furnace (lit:true)", "oak_door (half:upper)".
# The uint16 per-cell state in the chunk is mostly runtime/dirty flags (bit5=0x20
# etc.) and is NOT the primary source of Minecraft block states for these variants.
#
# Palette entries are (name, states) pairs so lit/unlit, head/foot, axis, etc.
# do not collapse into one NBT entry.

BlockSpec = tuple[str, dict]  # (bedrock_name, states)

# Names in blocks.txt that differ from modern Bedrock identifiers
# Verified against wiki + PrismarineJS bedrock blocks + Mojang bedrock-samples
NAME_ALIASES: dict[str, str] = {
    "melon": "melon_block",
    "bricks": "brick_block",
    "end_bricks": "end_bricks",
    "end_stone_brick_stairs": "end_brick_stairs",  # BE; slab stays end_stone_brick_slab
    "glowing_obsidian": "glowingobsidian",
    "mangrove_llanks": "mangrove_planks",
    "short_grass": "tallgrass",
    # snow: EXPS "snow" = cover layer; EXPS "snow_block" = full block
    "snow": "snow_layer",
    "snow_block": "snow",
    # sugar cane block is still "reeds" in Bedrock save format
    "sugar_cane": "reeds",
    "rooted_dirt": "dirt_with_roots",
    # oak uses legacy unprefixed names in Bedrock
    "oak_door": "wooden_door",
    "oak_fence_gate": "fence_gate",
    "oak_trapdoor": "trapdoor",
    # beds are a single "bed" block
    "red_bed": "bed",
    # stone slab: invalid "stone_slab" → normal_stone_slab (smooth is separate)
    "stone_slab": "normal_stone_slab",
    # Java smooth_deepslate does not exist in BE → polished_deepslate family
    "smooth_deepslate": "polished_deepslate",
    "smooth_deepslate_slab": "polished_deepslate_slab",
    "smooth_deepslate_stairs": "polished_deepslate_stairs",
    "flowering_azalea_leaves": "azalea_leaves_flowered",
    # Ice melts near light sources; packed_ice does not (always-on remap)
    "ice": "packed_ice",
}

# Default states required by modern Bedrock so the client does not reset / update-block
DEFAULT_STATES: dict[str, dict] = {
    "grass_block": {"snowy": Byte(0)},
    "oak_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "birch_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "spruce_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "jungle_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "acacia_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "dark_oak_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "azalea_leaves": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "azalea_leaves_flowered": {"persistent_bit": Byte(1), "update_bit": Byte(0)},
    "oak_log": {"pillar_axis": String("y")},
    "birch_log": {"pillar_axis": String("y")},
    "spruce_log": {"pillar_axis": String("y")},
    "jungle_log": {"pillar_axis": String("y")},
    "acacia_log": {"pillar_axis": String("y")},
    "dark_oak_log": {"pillar_axis": String("y")},
    "crimson_stem": {"pillar_axis": String("y")},
    "warped_stem": {"pillar_axis": String("y")},
    "hay_block": {"pillar_axis": String("y")},
    "purpur_pillar": {"pillar_axis": String("y")},
    # slabs → bottom half
    "oak_slab": {"minecraft:vertical_half": String("bottom")},
    "cobblestone_slab": {"minecraft:vertical_half": String("bottom")},
    "normal_stone_slab": {"minecraft:vertical_half": String("bottom")},
    "smooth_stone_slab": {"minecraft:vertical_half": String("bottom")},
    "andesite_slab": {"minecraft:vertical_half": String("bottom")},
    "brick_slab": {"minecraft:vertical_half": String("bottom")},
    "mossy_cobblestone_slab": {"minecraft:vertical_half": String("bottom")},
    "smooth_sandstone_slab": {"minecraft:vertical_half": String("bottom")},
    "deepslate_brick_slab": {"minecraft:vertical_half": String("bottom")},
    "stone_brick_slab": {"minecraft:vertical_half": String("bottom")},
    "birch_slab": {"minecraft:vertical_half": String("bottom")},
    "spruce_slab": {"minecraft:vertical_half": String("bottom")},
    "dark_oak_slab": {"minecraft:vertical_half": String("bottom")},
    "acacia_slab": {"minecraft:vertical_half": String("bottom")},
    "jungle_slab": {"minecraft:vertical_half": String("bottom")},
    "mangrove_slab": {"minecraft:vertical_half": String("bottom")},
    "cherry_slab": {"minecraft:vertical_half": String("bottom")},
    "crimson_slab": {"minecraft:vertical_half": String("bottom")},
    "warped_slab": {"minecraft:vertical_half": String("bottom")},
    "blackstone_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_blackstone_brick_slab": {"minecraft:vertical_half": String("bottom")},
    "cobbled_deepslate_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_blackstone_slab": {"minecraft:vertical_half": String("bottom")},
    "deepslate_tile_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_deepslate_slab": {"minecraft:vertical_half": String("bottom")},
    "tuff_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_tuff_slab": {"minecraft:vertical_half": String("bottom")},
    "tuff_brick_slab": {"minecraft:vertical_half": String("bottom")},
    "end_stone_brick_slab": {"minecraft:vertical_half": String("bottom")},
    "purpur_slab": {"minecraft:vertical_half": String("bottom")},
    "diorite_slab": {"minecraft:vertical_half": String("bottom")},
    "granite_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_diorite_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_andesite_slab": {"minecraft:vertical_half": String("bottom")},
    "polished_granite_slab": {"minecraft:vertical_half": String("bottom")},
    # stairs — default north, not upside-down
    "oak_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "andesite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "mossy_cobblestone_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "smooth_sandstone_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "deepslate_brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "stone_brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "birch_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "spruce_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "dark_oak_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "acacia_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "jungle_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "mangrove_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "cherry_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "crimson_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "warped_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "blackstone_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_blackstone_brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "cobbled_deepslate_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_blackstone_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "deepslate_tile_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_deepslate_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "end_brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "tuff_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_tuff_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "tuff_brick_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "stone_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "purpur_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "diorite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "granite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_diorite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_andesite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    "polished_granite_stairs": {"upside_down_bit": Byte(0), "weirdo_direction": Int(0)},
    # directional / interactive defaults
    "chest": {"minecraft:cardinal_direction": String("north")},
    "trapped_chest": {"minecraft:cardinal_direction": String("north")},
    "furnace": {"minecraft:cardinal_direction": String("north")},
    "lit_furnace": {"minecraft:cardinal_direction": String("north")},
    "observer": {"minecraft:facing_direction": String("north"), "powered_bit": Byte(0)},
    "end_rod": {"facing_direction": Int(1)},  # up
    "torch": {"torch_facing_direction": String("top")},
    "soul_torch": {"torch_facing_direction": String("top")},
    "redstone_torch": {"torch_facing_direction": String("top")},
    "ladder": {"facing_direction": Int(2)},  # north
    "vine": {"vine_direction_bits": Int(1)},  # south face — renders
    "trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},  # oak
    "fence_gate": {"direction": Int(0), "open_bit": Byte(0), "in_wall_bit": Byte(0)},  # oak
    "wooden_door": {
        "direction": Int(0),
        "door_hinge_bit": Byte(0),
        "open_bit": Byte(0),
        "upper_block_bit": Byte(0),
    },
    "bed": {
        "direction": Int(0),
        "head_piece_bit": Byte(0),
        "occupied_bit": Byte(0),
    },
    "iron_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "acacia_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "bamboo_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "birch_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "cherry_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "copper_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "crimson_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "dark_oak_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "jungle_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "mangrove_trapdoor": {"direction": Int(0), "open_bit": Byte(0), "upside_down_bit": Byte(0)},
    "snow_layer": {"height": Int(0)},  # 0 = 1 layer
    "water": {"liquid_depth": Int(0)},
    "lava": {"liquid_depth": Int(0)},
    "flowing_water": {"liquid_depth": Int(0)},
    "flowing_lava": {"liquid_depth": Int(0)},
    "redstone_lamp": {},
    "lit_redstone_lamp": {},
    "reeds": {"age": Int(0)},
    "dirt_with_roots": {},
    "polished_deepslate": {},
    "snow": {},  # full snow block
}


def _parse_blocks_txt_comment(line: str) -> str:
    """Return the trailing comment/name field (after numeric columns and * / #)."""
    parts = line.split()
    i = 0
    while i < len(parts):
        try:
            int(parts[i])
            i += 1
        except ValueError:
            break
    rest = parts[i:]
    while rest and rest[0] in ("*", "#"):
        rest = rest[1:]
    return " ".join(rest)


def _states_from_annotation(base: str, annotation: str) -> dict:
    """Map blocks.txt parenthetical annotations to Bedrock states."""
    a = annotation.strip().lower()
    st: dict = {}
    if "lit:true" in a:
        # handled by renaming to lit_* variants where applicable
        pass
    if "snowy:true" in a:
        st["snowy"] = Byte(1)
    if "part:head" in a:
        st["head_piece_bit"] = Byte(1)
        st["direction"] = Int(0)
        st["occupied_bit"] = Byte(0)
    if "part:foot" in a:
        st["head_piece_bit"] = Byte(0)
        st["direction"] = Int(0)
        st["occupied_bit"] = Byte(0)
    if "half:upper" in a:
        st["upper_block_bit"] = Byte(1)
        st["direction"] = Int(0)
        st["door_hinge_bit"] = Byte(0)
        st["open_bit"] = Byte(0)
    if "half:lower" in a:
        st["upper_block_bit"] = Byte(0)
        st["direction"] = Int(0)
        st["door_hinge_bit"] = Byte(0)
        st["open_bit"] = Byte(0)
    if "axis:x" in a or "axis:z" in a:
        # horizontal log/hay — default to x (EXPS does not distinguish x vs z in the id)
        st["pillar_axis"] = String("x")
    return st


def _resolve_name_and_states(raw_comment: str) -> BlockSpec:
    """Parse 'furnace (lit:true)' → ('lit_furnace', {cardinal…})."""
    if not raw_comment:
        return ("stone", {})
    # Split base and parenthetical annotation
    if "(" in raw_comment:
        base = raw_comment.split("(", 1)[0].strip()
        annotation = raw_comment.split("(", 1)[1]
    else:
        base = raw_comment.strip()
        annotation = ""

    # Strip leftover descriptive text after annotation for glowing_obsidian line
    if base.startswith("glowing_obsidian"):
        base = "glowing_obsidian"

    base = NAME_ALIASES.get(base, base)

    # Variant renames driven by annotation
    if "lit:true" in annotation.lower():
        if base == "furnace":
            base = "lit_furnace"
        elif base == "redstone_lamp":
            base = "lit_redstone_lamp"

    states = dict(DEFAULT_STATES.get(base, {}))
    states.update(_states_from_annotation(base, annotation))
    return (base, states)


def load_blocks_txt(path: Path) -> dict[int, BlockSpec]:
    """EXPS block id → (bedrock_name, states)."""
    out: dict[int, BlockSpec] = {0: ("air", {})}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        try:
            idx = int(parts[0])
        except ValueError:
            continue
        comment = _parse_blocks_txt_comment(line)
        if not comment:
            out[idx] = ("air", {}) if idx == 0 else ("stone", {})
            continue
        out[idx] = _resolve_name_and_states(comment)
    return out


# Optional "stability" remaps: prefer invisible light + carpets over rods/plates
# that can break redstone/physics parity with Exploration. Default mapping stays
# faithful (end_rod, birch/dark_oak pressure plates).
STABILITY_REMAPS: dict[str, BlockSpec] = {
    # End rod emits light level 14; BE 1.21+ uses split ids light_block_0..15
    "end_rod": ("light_block_14", {}),
    "birch_pressure_plate": ("white_carpet", {}),
    "dark_oak_pressure_plate": ("brown_carpet", {}),
}


def apply_stability_remaps(mapping: dict[int, BlockSpec]) -> dict[int, BlockSpec]:
    """Return a copy of mapping with stability substitutions applied."""
    out: dict[int, BlockSpec] = {}
    for eid, (name, states) in mapping.items():
        if name in STABILITY_REMAPS:
            out[eid] = STABILITY_REMAPS[name]
        else:
            out[eid] = (name, dict(states))
    return out


def exp_to_block(mapping: dict[int, BlockSpec], exp_id: int) -> BlockSpec:
    return mapping.get(exp_id & 0xFF, ("stone", {}))


def exp_to_name(mapping: dict[int, BlockSpec], exp_id: int) -> str:
    """Backward-compatible name-only lookup (flat surface measure, etc.)."""
    return exp_to_block(mapping, exp_id)[0]


# ---------------------------------------------------------------------------
# EXPS uint16 state → Bedrock block states
# ---------------------------------------------------------------------------
# Proven from GridData::SetCell / GetBlockMesh / GetWaterBlockHeight /
# SetLiquidState / AddLiquidSource (Ghidra) + save00/09/45 histograms:
#   bits 0–1  direction / facing (0..3)
#   bit  2    secondary (slab top, door/gate open, end_rod axis, …)
#   bit  3    tertiary (trapdoor open / upside-down)
#   bit  5    content occupancy (ignore for mapping)
#   bits 6–9  (0x3c0)  liquid presence (lava path / LiquidType≠0; see 0xc3c0)
#   bits 10–12 (0x1c00) liquid level 0..7 (0 = full source; higher = lower)
#   bit  13   (0x2000)  liquid presence (water path / LiquidType=0; see 0xe000)
#   bits 14–15 runtime / dirty (ignore for export)
#
# Liquids are almost never stored as block id 5 (water material). In real saves
# pure water is air (id 0) + liquid state bits. Solid + liquid bits = waterlogged.
#
# EXPS direction (ladder/torch cross in save09):
#   0 = East (+X),  1 = North (-Z),  2 = South (+Z),  3 = West (-X)
# Bedrock stairs weirdo_direction: 0=E, 1=W, 2=S, 3=N
# Bedrock door/bed/gate direction: 0=S, 1=W, 2=N, 3=E
# Bedrock ladder facing_direction: 2=N, 3=S, 4=W, 5=E
# Bedrock vine bits: S=1, W=2, N=4, E=8
#
# Rollback target: spatial mapping + inverted torch/furnace/observer/vine
# (state before +90° CW and before per-type trapdoor split)

# Chest/furnace/observer: from user feedback on dir0/dir1 pairs
# (swap 0↔1 vs spatial, then 180° for chest ≡ swap 0↔1 vs old OPP)
_DIR_CARDINAL = ("south", "west", "north", "east")
_DIR_CARDINAL_OPP = ("south", "west", "north", "east")  # same after swap-0-1 of old OPP
_DIR_TO_WEIRDO = (3, 0, 2, 1)        # swap dir0↔dir1 (user stairs feedback)
_DIR_TO_DOOR = (3, 2, 0, 1)          # E N S W → door 3,2,0,1
# Door direction depends on open_bit (user feedback save09):
_DIR_TO_DOOR_CLOSED = (3, 0, 1, 2)  # second cycle step 1→3→2→1
_DIR_TO_DOOR_OPEN = (2, 3, 0, 1)    # open=1: swap dir0↔dir1 vs old map
_DIR_TO_GATE = (0, 3, 2, 1)        # +90° CW, then swap dir2↔dir3 (cyan cross)
# Trapdoor: cycle 3→1→0→2→3 of old door map (3,2,0,1)
_DIR_TO_TRAPDOOR = (2, 1, 3, 0)  # third cycle step
# Bed: second click of cycle 2→3→0→2 (dir1 unchanged): (1,2,3,0)
_DIR_TO_BED = (1, 2, 3, 0)
_DIR_TO_FACING_INT = (5, 2, 3, 4)    # E N S W → ladder 5,2,3,4
_DIR_TO_TORCH = ("west", "south", "north", "east")  # inverted vs spatial
_DIR_TO_VINE = (2, 1, 4, 8)          # inverted vs spatial
# end_rod: state&7 → facing after swap(0x21↔0x25 vs old) + invert all but 0x21
_END_ROD_FACING = (4, 1, 2, 5, 0, 3)  # 0..5 → W,up,N,E,down,S



# Liquid presence: GetWaterBlockHeight returns 0 only when BOTH masks clear.
# AddLiquidSource: LiquidType==0 → state 0xe000 (water, bit13); else → 0xc3c0 (lava, bits6-9).
EXPS_LIQUID_WATER_BIT = 0x2000
EXPS_LIQUID_LAVA_BITS = 0x03C0
EXPS_LIQUID_LEVEL_MASK = 0x1C00  # bits 10-12

# Bedrock liquid-in-block is a SECOND SubChunk storage layer (not Java waterlogged=).
# Layer 0 = primary block; layer 1 = water/lava or flowing_* with liquid_depth.
# Through editing any block can hold fluid on layer 1; we export that for all
# solid+water and solid+lava cells (lavalog is unofficial but often renders).

def liquid_block_spec(kind: str, level: int) -> BlockSpec:
    """Bedrock still/flowing liquid. liquid_depth 0 = source/full; 1–7 flowing."""
    depth = max(0, min(int(level), 7))
    if depth == 0:
        name = kind  # "water" / "lava"
    else:
        name = f"flowing_{kind}"
    return (name, {"liquid_depth": Int(depth)})


def detect_exps_liquid(state: int) -> tuple[str | None, int]:
    """Return (liquid_name_or_None, level 0..7) from EXPS uint16 state.

    Water: bit 13 (0x2000) — AddLiquidSource LiquidType==0 writes 0xe000.
    Lava:  bits 6–9 (0x3c0) without water bit — LiquidType≠0 writes 0xc3c0.
    Level: bits 10–12; 0 = full source.
    """
    level = (state & EXPS_LIQUID_LEVEL_MASK) >> 10
    if state & EXPS_LIQUID_WATER_BIT:
        return "water", level
    if state & EXPS_LIQUID_LAVA_BITS:
        return "lava", level
    return None, 0


def resolve_exps_liquid(
    spec: BlockSpec, state: int
) -> tuple[BlockSpec, BlockSpec | None]:
    """Map EXPS cell to Bedrock primary + optional secondary fluid layer.

    Returns (primary, secondary_or_None).
      air + water/lava  → primary = fluid block, no secondary
      solid + water     → primary = solid, secondary = water/flowing_water
      solid + lava      → primary = solid, secondary = lava/flowing_lava
      no liquid         → primary unchanged, no secondary
    """
    kind, level = detect_exps_liquid(state)
    if kind is None:
        return spec, None
    name, _st = spec
    if name == "air":
        return liquid_block_spec(kind, level), None
    # solid + water/lava → dual-layer (layer 1 holds the fluid)
    return spec, liquid_block_spec(kind, level)


def apply_exps_state(spec: BlockSpec, state: int) -> BlockSpec:
    """Overlay EXPS per-cell uint16 onto a base (name, states) from blocks.txt."""
    name, base = spec
    if name == "air":
        return spec

    st = dict(base)
    direction = state & 3
    bit2 = (state >> 2) & 1
    bit3 = (state >> 3) & 1
    cardinal = _DIR_CARDINAL[direction]
    weirdo = _DIR_TO_WEIRDO[direction]
    door_dir = _DIR_TO_DOOR[direction]
    facing_i = _DIR_TO_FACING_INT[direction]

    # --- slabs: bit2 = top half ---
    if name.endswith("_slab") or name in (
        "stone_block_slab",
        "normal_stone_slab",
        "smooth_stone_slab",
    ):
        st["minecraft:vertical_half"] = String("top" if bit2 else "bottom")
        return (name, st)

    # --- stairs: dir + optional upside-down (bit2) ---
    if name.endswith("_stairs"):
        st["weirdo_direction"] = Int(weirdo)
        st["upside_down_bit"] = Byte(bit2)
        return (name, st)

    # --- doors ---
    if name in (
        "wooden_door",
        "iron_door",
        "spruce_door",
        "birch_door",
        "jungle_door",
        "acacia_door",
        "dark_oak_door",
        "crimson_door",
        "warped_door",
        "mangrove_door",
        "cherry_door",
        "bamboo_door",
        "copper_door",
    ):
        st["open_bit"] = Byte(bit2)
        if bit2:
            st["direction"] = Int(_DIR_TO_DOOR_OPEN[direction])
        else:
            st["direction"] = Int(_DIR_TO_DOOR_CLOSED[direction])
        # upper_block_bit comes from blocks.txt annotation / base defaults
        return (name, st)

    # --- fence gates ---
    if name == "fence_gate" or name.endswith("_fence_gate"):
        gate_dir = _DIR_TO_GATE[direction]
        # dir 2/3 forced open; if EXPS had open=0, also flip 180° (open inward)
        if direction >= 2:
            st["open_bit"] = Byte(1)
            if bit2 == 0:
                gate_dir = (gate_dir + 2) % 4
        else:
            st["open_bit"] = Byte(bit2)
        st["direction"] = Int(gate_dir)
        st.setdefault("in_wall_bit", Byte(0))
        return (name, st)

    # --- trapdoors: bit2=upside_down, bit3=open ---
    if name == "trapdoor" or name.endswith("_trapdoor"):
        st["direction"] = Int(_DIR_TO_TRAPDOOR[direction])
        st["open_bit"] = Byte(bit3)
        st["upside_down_bit"] = Byte(bit2)
        return (name, st)

    # --- bed ---
    if name == "bed":
        st["direction"] = Int(_DIR_TO_BED[direction])
        # head_piece_bit from blocks.txt (separate EXPS ids)
        st.setdefault("occupied_bit", Byte(0))
        return (name, st)

    # --- chest (spatial dir = front; confirmed correct) ---
    if name in ("chest", "trapped_chest"):
        st["minecraft:cardinal_direction"] = String(cardinal)
        return (name, st)

    # --- furnace: inverted vs chest ---
    if name in ("furnace", "lit_furnace"):
        st["minecraft:cardinal_direction"] = String(_DIR_CARDINAL_OPP[direction])
        return (name, st)

    # --- observer: inverted facing ---
    if name == "observer":
        st["minecraft:facing_direction"] = String(_DIR_CARDINAL_OPP[direction])
        st.setdefault("powered_bit", Byte(0))
        return (name, st)

    # --- ladder (spatial dir confirmed correct) ---
    if name == "ladder":
        st["facing_direction"] = Int(facing_i)
        return (name, st)

    # --- torch family ---
    # EXPS: 0x21 (dir=1, bit2=0) = standing on block (top);
    # wall uses dir 0/2/3, and dir=1 with bit2 for north wall (0x25).
    if name in ("torch", "soul_torch", "redstone_torch", "unlit_redstone_torch"):
        if (state & 7) == 1:
            st["torch_facing_direction"] = String("top")
        else:
            st["torch_facing_direction"] = String(_DIR_TO_TORCH[direction])
        return (name, st)

    # --- end_rod: 6-way facing in state&7 ---
    if name == "end_rod":
        st["facing_direction"] = Int(_END_ROD_FACING[state & 7])
        return (name, st)

    # --- vine ---
    if name == "vine":
        st["vine_direction_bits"] = Int(_DIR_TO_VINE[direction])
        return (name, st)

    # --- horizontal logs / hay (axis already set to x by annotation; refine via dir) ---
    if name in (
        "oak_log",
        "birch_log",
        "spruce_log",
        "jungle_log",
        "acacia_log",
        "dark_oak_log",
        "crimson_stem",
        "warped_stem",
        "hay_block",
        "purpur_pillar",
    ):
        # If base already horizontal (axis x from annotation), pick x vs z from dir
        axis = st.get("pillar_axis")
        axis_val = getattr(axis, "value", axis) if axis is not None else "y"
        if axis_val in ("x", "z") or (isinstance(axis_val, str) and axis_val != "y"):
            st["pillar_axis"] = String("x" if direction in (1, 3) else "z")
        return (name, st)

    # --- snow layer height: no clear EXPS encoding beyond presence; keep default ---
    return (name, st)


# Numeric PE/Old IDs for LegacyTerrain (subset; unmapped → stone=1)
NAME_TO_PE = {
    "air": 0,
    "stone": 1,
    "grass": 2,
    "grass_block": 2,
    "dirt": 3,
    "cobblestone": 4,
    "planks": 5,
    "sapling": 6,
    "bedrock": 7,
    "water": 8,
    "flowing_water": 8,
    "lava": 10,
    "flowing_lava": 10,
    "sand": 12,
    "gravel": 13,
    "gold_ore": 14,
    "iron_ore": 15,
    "coal_ore": 16,
    "log": 17,
    "oak_log": 17,
    "leaves": 18,
    "oak_leaves": 18,
    "sponge": 19,
    "glass": 20,
    "lapis_ore": 21,
    "lapis_block": 22,
    "sandstone": 24,
    "noteblock": 25,
    "bed": 26,
    "golden_rail": 27,
    "detector_rail": 28,
    "sticky_piston": 29,
    "web": 30,
    "tallgrass": 31,
    "deadbush": 32,
    "piston": 33,
    "wool": 35,
    "yellow_flower": 37,
    "red_flower": 38,
    "brown_mushroom": 39,
    "red_mushroom": 40,
    "gold_block": 41,
    "iron_block": 42,
    "double_stone_slab": 43,
    "stone_slab": 44,
    "brick_block": 45,
    "tnt": 46,
    "bookshelf": 47,
    "mossy_cobblestone": 48,
    "obsidian": 49,
    "torch": 50,
    "fire": 51,
    "mob_spawner": 52,
    "oak_stairs": 53,
    "chest": 54,
    "redstone_wire": 55,
    "diamond_ore": 56,
    "diamond_block": 57,
    "crafting_table": 58,
    "farmland": 60,
    "furnace": 61,
    "lit_furnace": 62,
    "standing_sign": 63,
    "wooden_door": 64,
    "ladder": 65,
    "rail": 66,
    "stone_stairs": 67,
    "wall_sign": 68,
    "lever": 69,
    "stone_pressure_plate": 70,
    "iron_door": 71,
    "wooden_pressure_plate": 72,
    "redstone_ore": 73,
    "lit_redstone_ore": 74,
    "unlit_redstone_torch": 75,
    "redstone_torch": 76,
    "stone_button": 77,
    "snow_layer": 78,
    "ice": 79,
    "snow": 80,
    "cactus": 81,
    "clay": 82,
    "reeds": 83,
    "fence": 85,
    "pumpkin": 86,
    "netherrack": 87,
    "soul_sand": 88,
    "glowstone": 89,
    "portal": 90,
    "lit_pumpkin": 91,
    "cake": 92,
    "unpowered_repeater": 93,
    "powered_repeater": 94,
    "stained_glass": 95,
    "trapdoor": 96,
    "monster_egg": 97,
    "stonebrick": 98,
    "brown_mushroom_block": 99,
    "red_mushroom_block": 100,
    "iron_bars": 101,
    "glass_pane": 102,
    "melon_block": 103,
    "vine": 106,
    "fence_gate": 107,
    "brick_stairs": 108,
    "stone_brick_stairs": 109,
    "mycelium": 110,
    "waterlily": 111,
    "nether_brick": 112,
    "nether_brick_fence": 113,
    "nether_brick_stairs": 114,
    "nether_wart": 115,
    "enchanting_table": 116,
    "brewing_stand": 117,
    "cauldron": 118,
    "end_portal": 119,
    "end_portal_frame": 120,
    "end_stone": 121,
    "dragon_egg": 122,
    "redstone_lamp": 123,
    "lit_redstone_lamp": 124,
    "double_wooden_slab": 125,
    "wooden_slab": 126,
    "cocoa": 127,
    "sandstone_stairs": 128,
    "emerald_ore": 129,
    "ender_chest": 130,
    "tripwire_hook": 131,
    "tripwire": 132,
    "emerald_block": 133,
    "spruce_stairs": 134,
    "birch_stairs": 135,
    "jungle_stairs": 136,
    "command_block": 137,
    "beacon": 138,
    "cobblestone_wall": 139,
    "flower_pot": 140,
    "carrots": 141,
    "potatoes": 142,
    "wooden_button": 143,
    "skull": 144,
    "anvil": 145,
    "trapped_chest": 146,
    "light_weighted_pressure_plate": 147,
    "heavy_weighted_pressure_plate": 148,
    "unpowered_comparator": 149,
    "powered_comparator": 150,
    "daylight_detector": 151,
    "redstone_block": 152,
    "quartz_ore": 153,
    "hopper": 154,
    "quartz_block": 155,
    "quartz_stairs": 156,
    "activator_rail": 157,
    "dropper": 158,
    "stained_hardened_clay": 159,
    "stained_glass_pane": 160,
    "leaves2": 161,
    "log2": 162,
    "acacia_stairs": 163,
    "dark_oak_stairs": 164,
    "slime": 165,
    "iron_trapdoor": 167,
    "prismarine": 168,
    "sealantern": 169,
    "hay_block": 170,
    "carpet": 171,
    "hardened_clay": 172,
    "coal_block": 173,
    "packed_ice": 174,
    "double_plant": 175,
}


def name_to_pe(name: str) -> int:
    return NAME_TO_PE.get(name, 1)  # stone fallback


# ---------------------------------------------------------------------------
# EXPS volume indexing (from decompile)
# ---------------------------------------------------------------------------

def exp_index(lx: int, y: int, lz: int, H: int, *, swap_xz: bool = False) -> int:
    """
    Index into the decompressed EXPS chunk block_ids / states volume.

    From GridData::CopyRegionsToChunk + SetCell (Ghidra decompile):
      consecutive 16-byte runs are along the unit-stride axis (X);
      those runs are laid out successively for each Y; then Z strips.
    Confirmed on flat save03 (every layer mono only under this layout):

      index = lx + 16 * y + (16 * H) * lz     # X-fast, Y mid, Z outer

    --swap-xz uses the mirrored horizontal order:
      index = lz + 16 * y + (16 * H) * lx
    """
    if swap_xz:
        return lz + 16 * y + (16 * H) * lx
    return lx + 16 * y + (16 * H) * lz


# ---------------------------------------------------------------------------
# SubChunk encoder (Bedrock modern, tag 0x2F)
# Order inside 16³: Y-fast → bi = (lx<<8)|(lz<<4)|ly  (osm-to-bedrock formula)
# ---------------------------------------------------------------------------

BLOCK_VERSION = 17959425


def _states_key(states: dict) -> tuple:
    """Hashable key for palette de-duplication."""
    items = []
    for k in sorted(states.keys()):
        v = states[k]
        # nbtlib types → plain python for hashing
        if hasattr(v, "value"):
            items.append((k, v.value if not isinstance(v.value, (bytes, bytearray)) else bytes(v.value)))
        else:
            items.append((k, v))
    return tuple(items)


def _write_block_nbt(name: str, states: dict) -> bytes:
    tag = Compound(
        {
            "name": String(f"minecraft:{name}"),
            "states": Compound(states),
            "version": Int(BLOCK_VERSION),
        }
    )
    buf = BytesIO()
    buf.write(bytes([10]))  # TAG_Compound
    buf.write(struct.pack("<H", 0))
    tag.write(buf, byteorder="little")
    return buf.getvalue()


def _encode_block_storage(blocks_16: list[BlockSpec]) -> bytes:
    """One SubChunk block storage: (bitsPerBlock<<1), indices, palette NBT."""
    assert len(blocks_16) == 4096
    palette: list[BlockSpec] = []
    index_of: dict[tuple, int] = {}
    indices = [0] * 4096
    for i, spec in enumerate(blocks_16):
        name, states = spec
        key = (name, _states_key(states))
        if key not in index_of:
            index_of[key] = len(palette)
            palette.append(spec)
        indices[i] = index_of[key]

    raw = bytes(indices[i] & 0xFF for i in range(4096))
    if len(raw) % 4:
        raw += b"\x00" * (4 - len(raw) % 4)

    out = bytearray([(8 << 1)])  # 8 bits per block, no runtime network bit
    out += raw
    out += struct.pack("<I", len(palette))
    for name, states in palette:
        out += _write_block_nbt(name, states)
    return bytes(out)


def encode_subchunk(
    blocks_16: list[BlockSpec],
    liquid_16: list[BlockSpec] | None = None,
) -> bytes:
    """SubChunk v8. Optional second storage = Bedrock waterlogging layer.

    blocks_16: primary layer (solid / pure fluid / air), index (lx<<8)|(lz<<4)|ly.
    liquid_16: secondary layer — water/lava/flowing_* or air; when any non-air,
    writes storage count 2 (Bedrock co-located fluid / waterlog-style).
    """
    assert len(blocks_16) == 4096
    use_liquid = False
    if liquid_16 is not None:
        assert len(liquid_16) == 4096
        use_liquid = any(spec[0] != "air" for spec in liquid_16)

    if use_liquid:
        out = bytearray([8, 2])  # version 8, two storages
        out += _encode_block_storage(blocks_16)
        out += _encode_block_storage(liquid_16)  # type: ignore[arg-type]
    else:
        out = bytearray([8, 1])  # version 8, one storage
        out += _encode_block_storage(blocks_16)
    return bytes(out)


# ---------------------------------------------------------------------------
# LegacyTerrain (tag 0x30) — true Old / PE pre-1.2 format
# ---------------------------------------------------------------------------

def encode_legacy_terrain(
    block_ids: bytes,
    height: int,
    mapping: dict[int, str],
    *,
    states: bytes | None = None,
    swap_xz: bool = False,
) -> bytes:
    """
    Build classic 83200-byte LegacyTerrain blob.
    Height > 128 is truncated; height < 128 is padded with air.
    PE order: x * 2048 + z * 128 + y
    """
    H = height
    blocks = bytearray(32768)   # 16*16*128
    data = bytearray(16384)     # nibble
    sky = bytearray(16384)      # 4-bit sky light
    block_light = bytearray(16384)

    for lz in range(16):
        for lx in range(16):
            for y in range(min(H, 128)):
                ei = exp_index(lx, y, lz, H, swap_xz=swap_xz)
                if ei >= len(block_ids):
                    pe = 0
                else:
                    name = exp_to_name(mapping, block_ids[ei])
                    # Resolve pure liquid cells (air + liquid state) to PE water/lava
                    if states is not None and ei * 2 + 1 < len(states):
                        st_u16 = states[ei * 2] | (states[ei * 2 + 1] << 8)
                        kind, level = detect_exps_liquid(st_u16)
                        if kind is not None and name == "air":
                            name = kind if level == 0 else f"flowing_{kind}"
                    pe = name_to_pe(name)
                bi = lx * 2048 + lz * 128 + y
                blocks[bi] = pe & 0xFF
                nibble_i = bi // 2
                if bi & 1:
                    sky[nibble_i] = (sky[nibble_i] & 0x0F) | 0xF0
                else:
                    sky[nibble_i] = (sky[nibble_i] & 0xF0) | 0x0F

    return bytes(blocks + data + sky + block_light)  # 83200


def chunk_blocks_from_exps(
    block_ids: bytes,
    height: int,
    mapping: dict[int, BlockSpec],
    *,
    states: bytes | None = None,
    swap_xz: bool = False,
    y_offset: int = 0,
) -> dict[int, tuple[list[BlockSpec], list[BlockSpec]]]:
    """Build modern subchunk layers from EXPS volume.

    Returns dict: section_y -> (primary_4096, secondary_4096).
    secondary is all air unless a solid cell has EXPS water or lava
    (dual-layer fluid). Pure fluid cells sit on the primary layer only.
    """
    air: BlockSpec = ("air", {})
    layers: dict[int, tuple[list[BlockSpec], list[BlockSpec]]] = {}
    H = height
    max_y = min(H, 128)
    n_ids = len(block_ids)
    for y in range(max_y):
        world_y = y + y_offset
        if world_y < -64 or world_y > 319:
            continue
        sy = world_y // 16 if world_y >= 0 else -((-world_y - 1) // 16 + 1)
        ly = world_y - sy * 16
        if sy not in layers:
            layers[sy] = ([air] * 4096, [air] * 4096)
        primary, secondary = layers[sy]
        for lz in range(16):
            for lx in range(16):
                ei = exp_index(lx, y, lz, H, swap_xz=swap_xz)
                bi = (lx << 8) | (lz << 4) | ly
                if ei < n_ids:
                    spec = exp_to_block(mapping, block_ids[ei])
                    if states is not None and ei * 2 + 1 < len(states):
                        st_u16 = states[ei * 2] | (states[ei * 2 + 1] << 8)
                        spec = apply_exps_state(spec, st_u16)
                        prim, sec = resolve_exps_liquid(spec, st_u16)
                    else:
                        prim, sec = spec, None
                else:
                    prim, sec = air, None
                primary[bi] = prim
                if sec is not None:
                    secondary[bi] = sec
    return layers


def measure_flat_surface_y(
    chunks: dict,
    mapping: dict[int, str],
    *,
    swap_xz: bool = False,
    sample: int = 32,
) -> int:
    """Highest mostly-solid Y of the bottom stack (= flat ground surface)."""
    from collections import Counter

    y_solid: Counter = Counter()
    for i, ((_c, _z), ch) in enumerate(chunks.items()):
        if i >= sample:
            break
        H = ch.height
        for y in range(min(H, 64)):
            n = 0
            for lz in range(16):
                for lx in range(16):
                    ei = exp_index(lx, y, lz, H, swap_xz=swap_xz)
                    if ei < len(ch.block_ids):
                        name = exp_to_name(mapping, ch.block_ids[ei])
                        if name != "air":
                            n += 1
            if n > 128:
                y_solid[y] += 1
    if not y_solid:
        return 3
    surface = 0
    for y in range(64):
        if y_solid.get(y, 0) > 0:
            surface = y
        elif surface > 0:
            break
    return surface


def flat_layers_json(surface_y: int) -> str:
    """
    FlatWorldLayers so the grass ends at surface_y.

    Bedrock places FlatWorldLayers starting at y=0 (not -64), regardless of
    modern world height. Therefore:
      total = surface_y + 1  →  bedrock 1 + dirt (total-2) + grass 1
      surface_y=3 → 4 layers → grass at y=3 (matches EXPS flat surface).
    Adding an extra 64 pushed the surface to surface_y+64 (observed bug).
    """
    total = max(1, int(surface_y) + 1)
    dirt = max(0, total - 2)
    layers = ['{"block_name":"minecraft:bedrock","count":1}']
    if dirt > 0:
        layers.append(f'{{"block_name":"minecraft:dirt","count":{dirt}}}')
    layers.append('{"block_name":"minecraft:grass_block","count":1}')
    return (
        '{"biome_id":1,"block_layers":['
        + ",".join(layers)
        + '],"encoding_version":6,"structure_options":null}'
    )


def deepslate_fill_section(sy: int) -> list[BlockSpec]:
    """Filler for Infinite columns under EXPS (sections -4..-1)."""
    # deepslate bulk; bedrock strip only on the very bottom section at y=-64
    deep: BlockSpec = ("deepslate", {})
    bedr: BlockSpec = ("bedrock", {})
    blocks: list[BlockSpec] = [deep] * 4096
    if sy == -4:
        for i in range(4096):
            ly = i & 15
            if ly == 0:
                blocks[i] = bedr
    return blocks


def chunk_key(cx: int, cz: int, tag: int, sub: int | None = None) -> bytes:
    k = struct.pack("<ii", cx, cz) + bytes([tag & 0xFF])
    if sub is not None:
        k += struct.pack("<b", sub)
    return k


# ---------------------------------------------------------------------------
# level.dat (Old / Limited)
# ---------------------------------------------------------------------------

def write_level_dat(
    path: Path,
    *,
    name: str,
    seed: int,
    spawn: tuple[int, int, int],
    player_pos: tuple[float, float, float],
    player_rot: tuple[float, float],
    limited_width: int,
    limited_depth: int,
    origin: tuple[int, int, int],
    generator: int = 0,
    flat_layers: str | None = None,
    world_time: int = 0,
    flying: bool = False,
) -> None:
    """
    generator: 0=Old, 1=Infinite, 2=Flat.

    Version strategy for height (-64..320) without 1.16 compatibility lock:
      - baseGameVersion = "*"  (unlocked; not pinned below 1.18)
      - lastOpenedWithVersion = 1.17.40  (looks like a pre-1.18 save so the
        client still runs the height-migration path / may show World Update)
      - InventoryVersion / MinimumCompatibleClientVersion modern enough to open
      - StorageVersion 10 for modern subchunk format

    FlatWorldLayers must be passed in for Generator=2 so the dirt stack reaches
    the same surface Y as the EXPS content (measured, not hard-coded).
    """
    if flat_layers is None:
        if generator == 2:
            flat_layers = (
                '{"biome_id":1,"block_layers":['
                '{"block_name":"minecraft:bedrock","count":1},'
                '{"block_name":"minecraft:dirt","count":2},'
                '{"block_name":"minecraft:grass_block","count":1}'
                '],"encoding_version":6,"structure_options":null}'
            )
        else:
            flat_layers = (
                '{"biome_id":1,"block_layers":[{"block_name":"minecraft:air","count":1}],'
                '"encoding_version":6,"structure_options":null}'
            )

    root = Compound(
        {
            "LevelName": String(name),
            "Generator": Int(generator),
            "GameType": Int(1),
            "RandomSeed": Long(seed),
            "StorageVersion": Int(10),
            "NetworkVersion": Int(766),
            "SpawnX": Int(spawn[0]),
            "SpawnY": Int(spawn[1]),
            "SpawnZ": Int(spawn[2]),
            "LimitedWorldWidth": Int(limited_width),
            "LimitedWorldDepth": Int(limited_depth),
            "LimitedWorldOriginX": Int(origin[0]),
            "LimitedWorldOriginY": Int(origin[1]),
            "LimitedWorldOriginZ": Int(origin[2]),
            "FlatWorldLayers": String(flat_layers),
            "Time": Long(world_time),
            "LastPlayed": Long(int(time.time()) * 1000),
            "commandsEnabled": Byte(1),
            "showcoordinates": Byte(1),
            "spawnMobs": Byte(0),
            # Default for players who join (friends): vanilla Member = 1
            # Host/local player is elevated to Operator in ~local_player.
            "playerPermissionsLevel": Int(1),
            "permissionsLevel": Int(1),
            "MultiplayerGame": Byte(1),
            "MultiplayerGameIntent": Byte(1),
            "abilities": Compound(
                {
                    # World default abilities aligned with Member (not Visitor).
                    # Host overrides these via ~local_player (Operator).
                    "build": Byte(1),
                    "mine": Byte(1),
                    "doorsandswitches": Byte(1),
                    "opencontainers": Byte(1),
                    "attackmobs": Byte(1),
                    "attackplayers": Byte(1),
                    "op": Byte(0),
                    "teleport": Byte(0),
                    "flying": Byte(int(flying)),
                    "flySpeed": Float(0.05),
                    "instabuild": Byte(1),  # GameType creative
                    "invulnerable": Byte(1),
                    "mayfly": Byte(1),
                    "lightning": Byte(0),
                    "mute": Byte(0),
                    "worldbuilder": Byte(0),
                    "walkSpeed": Float(0.1),
                    "verticalFlySpeed": Float(1.0),
                }
            ),
            # Pre-1.18 lastOpened → migration path; unlocked baseGameVersion
            "lastOpenedWithVersion": List[Int]([1, 17, 40, 0, 0]),
            "MinimumCompatibleClientVersion": List[Int]([1, 16, 0, 0, 0]),
            "InventoryVersion": String("1.21.50"),
            "baseGameVersion": String("*"),
            "WorldVersion": Int(1),
            "netherScale": Int(8),
            "spawnVillagersFromRevolts": Byte(0),
            "SpawnMobs": Byte(0),
            "IsNightWorld": Byte(0),
            "eduOffer": Int(0),
            "player": Compound(
                {
                    "Pos": List[Float](
                        [Float(player_pos[0]), Float(player_pos[1]), Float(player_pos[2])]
                    ),
                    "Rotation": List[Float](
                        [Float(player_rot[1]), Float(player_rot[0])]
                    ),
                    "DimensionId": Int(0),
                    "PlayerGameMode": Int(1),
                }
            ),
        }
    )
    nbt_file = nbtlib.File(root, byteorder="little", gzipped=False)
    buf = BytesIO()
    nbt_file.write(buf, byteorder="little")
    raw = buf.getvalue()
    path.write_bytes(struct.pack("<ii", 10, len(raw)) + raw)


def _build_local_player_nbt(
    pos: tuple[float, float, float],
    rot: tuple[float, float],
    flying: bool = False,
) -> bytes:
    # Vanilla walking speed comes from Attributes.generic.movementSpeed (0.1),
    # not only from abilities.walkSpeed. SampleVanillaMCBEWorld confirms this.
    #
    # Permission levels (Bedrock): 0=Visitor, 1=Member, 2=Operator.
    # Local host must be Operator with full ability flags; otherwise the UI can
    # show "Member" while build/mine/doors are effectively Visitor (broken).
    root = Compound(
        {
            "Pos": List[Float]([Float(pos[0]), Float(pos[1]), Float(pos[2])]),
            "Rotation": List[Float]([Float(rot[1]), Float(rot[0])]),
            "DimensionId": Int(0),
            "PlayerGameMode": Int(1),  # Creative
            "id": Int(63),  # player entity id
            "OnGround": Byte(1),
            "Motion": List[Float]([Float(0.0), Float(0.0), Float(0.0)]),
            "permissionsLevel": Int(2),
            "playerPermissionsLevel": Int(2),
            "abilities": Compound(
                {
                    "build": Byte(1),
                    "mine": Byte(1),
                    "doorsandswitches": Byte(1),
                    "opencontainers": Byte(1),
                    "attackmobs": Byte(1),
                    "attackplayers": Byte(1),
                    "op": Byte(1),
                    "teleport": Byte(1),
                    "flying": Byte(int(flying)),
                    "flySpeed": Float(0.05),
                    "instabuild": Byte(1),
                    "invulnerable": Byte(1),
                    "mayfly": Byte(1),
                    "lightning": Byte(0),
                    "mute": Byte(0),
                    "worldbuilder": Byte(1),
                    "walkSpeed": Float(0.1),
                    "verticalFlySpeed": Float(1.0),
                    "permissionsLevel": Int(2),
                    "playerPermissionsLevel": Int(2),
                }
            ),
            "Attributes": List[Compound](
                [
                    Compound(
                        {
                            "Name": String("generic.movementSpeed"),
                            "Base": Float(0.1),
                            "Current": Float(0.1),
                        }
                    ),
                ]
            ),
        }
    )
    f = nbtlib.File(root, byteorder="little", gzipped=False)
    buf = BytesIO()
    f.write(buf, byteorder="little")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

LEVELDB_BATCH_CHUNKS = 40  # flush LevelDB every N chunks (memory bound)


def _flush_leveldb_pairs(db: LevelDBWriter, pairs: list[dict]) -> None:
    """Hand key/value pairs (hex strings) to the LevelDB writer."""
    db.put_many((bytes.fromhex(p["key"]), bytes.fromhex(p["value"])) for p in pairs)


def _chunk_to_pairs(
    *,
    cx: int,
    cz: int,
    block_ids: bytes,
    states: bytes,
    height: int,
    mapping: dict,
    swap_xz: bool,
    generator: int,
    use_legacy: bool,
    y_offset: int = 0,
) -> list[dict[str, str]]:
    """Encode one EXPS chunk into LevelDB key/value pairs (hex)."""
    pairs: list[dict[str, str]] = []
    if use_legacy:
        payload = encode_legacy_terrain(
            block_ids, height, mapping, states=states, swap_xz=swap_xz
        )
        pairs.append({"key": chunk_key(cx, cz, 0x30).hex(), "value": payload.hex()})
    else:
        layers = chunk_blocks_from_exps(
            block_ids,
            height,
            mapping,
            states=states,
            swap_xz=swap_xz,
            y_offset=y_offset,
        )
        heightmap = [0] * 256
        if generator == 1:
            air_list: list[BlockSpec] = [("air", {})] * 4096
            for sy in range(-4, 0):
                if sy not in layers:
                    layers[sy] = (deepslate_fill_section(sy), list(air_list))
            # a shifted world leaves a gap (or a bedrock floor) under the save
            for wy in range(min(y_offset, 0) // 16 * 16, max(y_offset, 0) + 1):
                sy, ly = wy // 16, wy % 16
                if y_offset == 0:
                    break
                if sy not in layers:
                    layers[sy] = ([("air", {})] * 4096, list(air_list))
                primary = layers[sy][0]
                for column in range(256):
                    bi = (column << 4) | ly
                    if wy < y_offset or primary[bi][0] == "bedrock":
                        primary[bi] = ("deepslate", {})
        for sy in sorted(layers.keys()):
            blocks, liquids = layers[sy]
            pairs.append({
                "key": chunk_key(cx, cz, 0x2F, sy).hex(),
                "value": encode_subchunk(blocks, liquids).hex(),
            })
            if all(b[0] == "air" for b in blocks) and all(
                L[0] == "air" for L in liquids
            ):
                continue
            for lx in range(16):
                for lz in range(16):
                    for ly in range(15, -1, -1):
                        bi = (lx << 8) | (lz << 4) | ly
                        if blocks[bi][0] != "air" or liquids[bi][0] != "air":
                            h = sy * 16 + ly + 1
                            h_store = max(0, min(h + 64, 511))
                            idx = lz * 16 + lx
                            if h_store > heightmap[idx]:
                                heightmap[idx] = h_store
                            break
        d2 = bytearray(256 * 2 + 256)
        for i, h in enumerate(heightmap):
            struct.pack_into("<H", d2, i * 2, min(h, 511))
        for i in range(256):
            d2[512 + i] = 1  # plains biome
        pairs.append({"key": chunk_key(cx, cz, 0x2D).hex(), "value": bytes(d2).hex()})

    pairs.append({"key": chunk_key(cx, cz, 0x2C).hex(), "value": bytes([40]).hex()})
    pairs.append({"key": chunk_key(cx, cz, 0x36).hex(), "value": struct.pack("<i", 2).hex()})
    return pairs


def _sample_flat_surface_y_from_reader(
    r: "ExpsReader",
    mapping: dict,
    *,
    swap_xz: bool = False,
    sample: int = 64,
) -> int:
    """Stream a few chunks and estimate flat ground surface (no full IR)."""
    from collections import Counter

    y_solid: Counter = Counter()
    n = 0
    for x_s, z_s, hdr, dec, start in r.iter_chunks():
        if n >= sample:
            break
        cd = ChunkData.from_bytes(dec, height=r.size_param)
        H = cd.height
        for y in range(min(H, 64)):
            solid = 0
            for lz in range(16):
                for lx in range(16):
                    ei = exp_index(lx, y, lz, H, swap_xz=swap_xz)
                    if ei < len(cd.block_ids):
                        name = exp_to_name(mapping, cd.block_ids[ei])
                        if name != "air":
                            solid += 1
            if solid > 128:
                y_solid[y] += 1
        n += 1
    if not y_solid:
        return 3
    surface = 0
    for y in range(64):
        if y_solid.get(y, 0) > 0:
            surface = y
        elif surface > 0:
            break
    return surface


log: Callable[[str], None] = print  # replaced by the GUI

BEDROCK_SEA_TOP = 62  # Y of the highest water block in a Bedrock ocean


def measure_water_top(r: "ExpsReader", mapping: dict, *, sample: int = 256) -> int:
    """
    Y of the highest sea water block in the save: the most common water surface
    near half height. Player-made pools elsewhere are ignored. Falls back to
    H//2 (seen in-game with Exploration worlds) when there is too little water.
    """
    from collections import Counter

    water_ids = {i for i, spec in mapping.items() if spec[0] in ("water", "flowing_water")}
    H = r.size_param
    half = H // 2
    tops: Counter = Counter()
    for n, (_x, _z, _hdr, dec, _start) in enumerate(r.iter_chunks()):
        if n >= sample:
            break
        def wet(cell: int) -> bool:
            # water is mostly a state bit (0x2000) on air or a solid block
            return dec[cell] in water_ids or bool(dec[H * 256 + cell * 2 + 1] & 0x20)

        for column in range(256):
            lx, lz = column & 15, column >> 4
            for y in range(min(H - 2, half + 4), max(-1, half - 5), -1):
                cell = lx + 16 * (y + H * lz)
                if wet(cell):
                    if not wet(cell + 16):
                        tops[y] += 1
                    break
    if sum(tops.values()) < 64:
        print(f"Not enough sea water to measure; assuming its top is at y={half}")
        return half
    return tops.most_common(1)[0][0]


def _write_world_icon(save: Path, world_root: Path) -> None:
    """saveNN.dds (game list screenshot) → world_icon.jpeg. Needs Pillow."""
    dds = save.with_suffix(".dds")
    if not dds.is_file():
        return
    try:
        from PIL import Image

        with Image.open(dds) as im:
            # rows come straight from glReadPixels, i.e. bottom-up
            im.convert("RGB").transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(
                world_root / "world_icon.jpeg", quality=90
            )
    except ImportError:
        print("Pillow not installed: world icon skipped (pip install pillow)")
    except (OSError, ValueError) as e:
        print(f"World icon skipped: {e}")


def find_blocks_txt() -> Path:
    here = Path(__file__).resolve().parent
    roots = [here.parent, here, Path(getattr(sys, "_MEIPASS", here))]
    for root in roots:
        if (root / "blocks.txt").is_file():
            return root / "blocks.txt"
    raise FileNotFoundError("blocks.txt not found")


class ConversionCancelled(Exception):
    """Raised when the cancel callback returns True."""


def export_world(
    exps_path: Path,
    out_dir: Path,
    *,
    world_name: str | None = None,
    max_chunks: int | None = None,
    blocks_txt: Path | None = None,
    swap_xz: bool = False,
    use_legacy: bool = False,
    force_generator: int | None = None,
    batch_chunks: int = LEVELDB_BATCH_CHUNKS,
    stability: bool = False,
    terraingen: list[Path] | None = None,
    fill_unvisited: bool = False,
    fill_radius: int = 8,
    force_fill: bool = False,
    y_offset: int | None = None,
    progress: Callable[[str, int, int | None], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Path:
    """
    Stream EXPS chunks → Bedrock LevelDB + .mcworld.

    Does not load the full world into RAM. LevelDB is flushed every
    ``batch_chunks`` columns so multi-thousand-chunk Earth saves work
    on ~1 GB hosts.

    ``stability``: optional remaps (end_rod→light_block_14, birch/dark_oak
    pressure plates→white/brown carpet). Ice→packed_ice is always on.
    """
    def tick(stage: str, done: int, total: int | None = None) -> None:
        if cancel and cancel():
            raise ConversionCancelled()
        if progress:
            progress(stage, done, total)

    blocks_txt = blocks_txt or find_blocks_txt()
    mapping = load_blocks_txt(blocks_txt)
    if stability:
        mapping = apply_stability_remaps(mapping)

    data = load_save(exps_path)
    r = ExpsReader(data)

    name = world_name or f"EXPS_{Path(exps_path).stem}"
    # the in-game name may contain anything, the folder and file name may not
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "EXPS_world"
    world_root = out_dir / safe
    if world_root.exists():
        shutil.rmtree(world_root)
    db_path = world_root / "db"
    db_path.mkdir(parents=True)

    # terrain_type (GameHeader): 0=Test/Flying, 1=Flat, 2=Earth, 3=Shore
    if force_generator is not None:
        generator = force_generator
    elif r.terrain_type in (2, 3):  # Earth, Shore
        generator = 1  # Infinite
    else:
        generator = 2  # Flat

    if y_offset is None:
        y_offset = 0
        if generator == 1 and not use_legacy:
            water_top = measure_water_top(r, mapping)
            y_offset = BEDROCK_SEA_TOP - water_top
            log(f"Sea level: save y={water_top}, shifting the world by {y_offset:+d}")
    elif use_legacy:
        y_offset = 0
    surface_y = None
    layers_json = None
    if generator == 2:
        surface_y = _sample_flat_surface_y_from_reader(
            r, mapping, swap_xz=swap_xz, sample=64
        )
        # re-open reader for the main pass (iter_chunks is one-shot over pages)
        r = ExpsReader(data)
        layers_json = flat_layers_json(surface_y)
        dirt_n = max(0, int(surface_y) + 1 - 2)
        log(
            f"FlatWorldLayers: matched to EXPS surface_y={surface_y} "
            f"(bedrock + dirt×{dirt_n} + grass) → grass top at y={surface_y}"
        )

    terrain_names = TERRAIN
    gen_names = {0: "Old", 1: "Infinite", 2: "Flat"}
    log(
        f"EXPS terrain_type={r.terrain_type} ({terrain_names.get(r.terrain_type, '?')}) "
        f"→ Generator={generator} ({gen_names.get(generator, '?')}), y_offset={y_offset} "
        f"[stream batch={batch_chunks}]"
    )

    def _pow2_chunks(n: int) -> int:
        for s in (16, 32, 64, 128, 256):
            if s >= n:
                return s
        return 256

    # LimitedWorld bounds from header (no need to scan all chunks first)
    width_blocks = max(16, r.max_x - r.min_x)
    depth_blocks = max(16, r.max_z - r.min_z)
    lim_w = _pow2_chunks(max(1, (width_blocks + 15) // 16))
    lim_d = _pow2_chunks(max(1, (depth_blocks + 15) // 16))
    origin_x = r.min_x
    origin_z = r.min_z

    player_x = float(r.floats_4c[0])
    player_y = float(r.floats_4c[1]) + y_offset
    player_z = float(r.floats_4c[2])
    pitch = float(r.floats_4c[3])
    yaw = float(r.floats_4c[4])
    spawn_x = int(round(player_x))
    spawn_z = int(round(player_z))
    spawn_y = max(-60, min(300, int(round(player_y))))
    if generator == 0:
        box_x1 = origin_x + lim_w * 16 - 1
        box_z1 = origin_z + lim_d * 16 - 1
        spawn_x = max(origin_x, min(box_x1, spawn_x))
        spawn_z = max(origin_z, min(box_z1, spawn_z))
        player_x = max(float(origin_x), min(float(box_x1), player_x))
        player_z = max(float(origin_z), min(float(box_z1), player_z))

    seed = r.seed & 0x7FFFFFFFFFFFFFFF
    # game clock: 1209600 ms per day from midnight; Minecraft tick 0 is 06:00
    world_time = ((r.time_of_day % 1209600) * 24000 // 1209600 - 6000) % 24000
    flying = bool(r.flags & 1)

    write_level_dat(
        world_root / "level.dat",
        name=name,
        seed=seed,
        spawn=(spawn_x, spawn_y, spawn_z),
        player_pos=(player_x, player_y, player_z),
        player_rot=(pitch, yaw + 180.0),
        limited_width=lim_w if generator == 0 else 0,
        limited_depth=lim_d if generator == 0 else 0,
        origin=(origin_x, 0, origin_z) if generator == 0 else (0, 0, 0),
        generator=generator,
        flat_layers=layers_json,
        world_time=world_time,
        flying=flying,
    )
    (world_root / "levelname.txt").write_text(name, encoding="utf-8")
    _write_world_icon(Path(exps_path), world_root)

    db = LevelDBWriter(db_path)
    pairs: list[dict[str, str]] = []
    written = 0
    written_set: set[tuple[int, int]] = set()
    H = r.size_param

    try:
        total_chunks = len(r.index_entries())
    except ValueError:
        total_chunks = None
    if max_chunks is not None and total_chunks is not None:
        total_chunks = min(total_chunks, max_chunks)
    tick("Converting chunks", 0, total_chunks)

    for x_s, z_s, hdr, dec, start in r.iter_chunks():
        tick("Converting chunks", written, total_chunks)
        if max_chunks is not None and written >= max_chunks:
            break
        cd = ChunkData.from_bytes(dec, height=H)
        cx = x_s // 16
        cz = z_s // 16
        pairs.extend(
            _chunk_to_pairs(
                cx=cx,
                cz=cz,
                block_ids=cd.block_ids,
                states=cd.states,
                height=cd.height,
                mapping=mapping,
                swap_xz=swap_xz,
                generator=generator,
                use_legacy=use_legacy,
                y_offset=y_offset,
            )
        )
        written_set.add((cx, cz))
        written += 1
        if written % batch_chunks == 0:
            _flush_leveldb_pairs(db, pairs)
            pairs = []
            log(f"  ... {written} chunks")

    if fill_unvisited or terraingen:
        helpers = terraingen or build_terraingen.helpers()
        if not helpers:
            log("No terrain helper available, unvisited chunks skipped")
        for cx, cz, ids, states in (terrain_fill.unvisited_chunks(
            r, helpers, written_set,
            radius=fill_radius, force=force_fill,
            limit=None if max_chunks is None else max(0, max_chunks - written),
        ) if helpers else ()):
            pairs.extend(_chunk_to_pairs(
                cx=cx, cz=cz, block_ids=ids, states=states, height=H,
                mapping=mapping, swap_xz=swap_xz, generator=generator,
                use_legacy=use_legacy, y_offset=y_offset,
            ))
            written_set.add((cx, cz))
            written += 1
            tick("Generating unvisited chunks", written, None)
            if written % batch_chunks == 0:
                _flush_leveldb_pairs(db, pairs)
                pairs = []
                log(f"  ... {written} chunks")

    # LimitedWorld air fill only for Old generator
    filled = 0
    if generator == 0:
        air_sub = encode_subchunk([("air", {})] * 4096)
        empty_hm = bytearray(256 * 2 + 256)
        for i in range(256):
            empty_hm[512 + i] = 1
        cx0 = origin_x // 16
        cz0 = origin_z // 16
        for dz in range(lim_d):
            for dx in range(lim_w):
                cx = cx0 + dx
                cz = cz0 + dz
                if (cx, cz) in written_set:
                    continue
                for sy in range(8):
                    pairs.append({
                        "key": chunk_key(cx, cz, 0x2F, sy).hex(),
                        "value": air_sub.hex(),
                    })
                pairs.append({"key": chunk_key(cx, cz, 0x2D).hex(), "value": bytes(empty_hm).hex()})
                pairs.append({"key": chunk_key(cx, cz, 0x2C).hex(), "value": bytes([40]).hex()})
                pairs.append({"key": chunk_key(cx, cz, 0x36).hex(), "value": struct.pack("<i", 2).hex()})
                filled += 1
                if len(pairs) >= batch_chunks * 12:
                    _flush_leveldb_pairs(db, pairs)
                    pairs = []
        log(f"Filled {filled} empty LimitedWorld cells with air columns")
    else:
        log(f"Generator={generator}: not filling outside EXPS chunks (client generates)")

    pairs.append({
        "key": b"~local_player".hex(),
        "value": _build_local_player_nbt(
            (player_x, player_y, player_z),
            (pitch, yaw + 180.0),
            flying,
        ).hex(),
    })
    _flush_leveldb_pairs(db, pairs)
    log("Writing database ...")
    db.close()

    meta = {
        "format": "bedrock_legacy_0x30" if use_legacy else "bedrock_subchunk_v8",
        "source": str(exps_path),
        "chunks_written": written,
        "generator": generator,
        "generator_name": gen_names.get(generator),
        "terrain_type": r.terrain_type,
        "terrain_name": terrain_names.get(r.terrain_type),
        "y_offset": y_offset,
        "flat_surface_y": surface_y if generator == 2 else None,
        "limited_width_chunks": lim_w if generator == 0 else 0,
        "limited_depth_chunks": lim_d if generator == 0 else 0,
        "origin_sw": [origin_x, 0, origin_z] if generator == 0 else None,
        "height_src": H,
        "swap_xz": swap_xz,
        "level_dat": "lastOpened=1.17.40, baseGameVersion=*, InventoryVersion=1.21.50",
        "exps_index": (
            "lz + 16*y + 16*H*lx" if swap_xz else "lx + 16*y + 16*H*lz"
        ),
        "stream_batch_chunks": batch_chunks,
        "stability": stability,
        "ice_as_packed_ice": True,
        "note": (
            "Earth/Shore→Infinite: shifted by y_offset to match sea level, deepslate below. "
            "Flat/Test→Flat: EXPS unshifted; FlatWorldLayers dirt stack aligns "
            "surface with measured EXPS ground height. "
            "Chunks streamed; LevelDB flushed in batches (fits large worlds in ~1GB). "
            "Always: ice→packed_ice. Optional --stability: end_rod→light_block_14, "
            "birch/dark_oak pressure plates→white/brown carpet."
        ),
    }
    (world_root / "exps_export_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    mcworld = out_dir / f"{safe}.mcworld"
    if mcworld.exists():
        mcworld.unlink()
    tick("Packing .mcworld", 0, None)
    with zipfile.ZipFile(mcworld, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in world_root.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(world_root).as_posix())

    log(f"Exported {written} chunks → {world_root}")
    log(f"mcworld: {mcworld}")
    log(f"Generator={generator} ({meta['generator_name']}), y_offset={y_offset}")
    if generator == 0:
        log(f"LimitedWorld {lim_w}x{lim_d} chunks, SW origin=({origin_x},0,{origin_z})")
    log(f"Player ({player_x:.1f},{player_y:.1f},{player_z:.1f})  spawn_y={spawn_y}")
    log(f"Index order: {meta['exps_index']}  legacy={use_legacy}")
    return mcworld


def _path_arg(text: str) -> Path:
    # cmd.exe turns "C:\dir\" into C:\dir" ; a quote is never valid in a Windows path
    return Path(text.strip().strip('"')).expanduser()


def main() -> None:
    import argparse

    # redirected Windows consoles use a legacy code page that lacks → and ×
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    ap = argparse.ArgumentParser(
        description=(
            "EXPS → Minecraft Bedrock exporter. "
            "Earth→Infinite, Flat/Test→Flat (auto). Modern level.dat so the "
            "client offers World Update (no 1.16 compatibility mode). "
            "Streams chunks and batches LevelDB writes (large worlds OK)."
        )
    )
    ap.add_argument("exps", type=_path_arg)
    ap.add_argument(
        "--terraingen", type=_path_arg, action="append", default=None,
        help="Use this terrain helper (repeatable); implies --fill-unvisited",
    )
    ap.add_argument(
        "--fill-unvisited", action="store_true",
        help="Generate chunks the game never stored (builds the helper on first use)",
    )
    ap.add_argument(
        "--fill-radius", type=int, default=8,
        help="Chunks around stored ones to generate (0 = whole world, default 8)",
    )
    ap.add_argument(
        "--force-fill", action="store_true",
        help="Generate even if the generator does not match the stored chunks",
    )
    ap.add_argument(
        "--y-offset", type=int, default=None,
        help="Vertical shift in blocks (default: auto, matches sea level in Earth/Shore)",
    )
    ap.add_argument(
        "-o",
        "--out",
        type=_path_arg,
        default=Path(__file__).resolve().parent.parent / "export",
    )
    ap.add_argument("--name", type=str, default=None)
    ap.add_argument("--max-chunks", type=int, default=None)
    ap.add_argument(
        "--batch-chunks",
        type=int,
        default=LEVELDB_BATCH_CHUNKS,
        help=f"LevelDB flush interval in chunks (default {LEVELDB_BATCH_CHUNKS})",
    )
    ap.add_argument(
        "--swap-xz",
        action="store_true",
        help="Mirror horizontal axes: lz+16*y+16*H*lx instead of lx+16*y+16*H*lz",
    )
    ap.add_argument(
        "--legacy",
        action="store_true",
        help="Write classic LegacyTerrain (tag 0x30) instead of SubChunk 0x2F",
    )
    ap.add_argument(
        "--generator",
        type=int,
        choices=(0, 1, 2),
        default=None,
        help="Force Bedrock Generator: 0=Old, 1=Infinite, 2=Flat (default: auto from EXPS terrain_type)",
    )
    ap.add_argument(
        "--stability",
        action="store_true",
        help=(
            "Stability remaps: end_rod→light_block_14, "
            "birch_pressure_plate→white_carpet, "
            "dark_oak_pressure_plate→brown_carpet. "
            "Default (without flag) keeps end_rod and pressure plates. "
            "ice→packed_ice is always applied."
        ),
    )
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    export_world(
        args.exps,
        args.out,
        world_name=args.name,
        max_chunks=args.max_chunks,
        swap_xz=args.swap_xz,
        use_legacy=args.legacy,
        force_generator=args.generator,
        batch_chunks=args.batch_chunks,
        stability=args.stability,
        terraingen=args.terraingen,
        fill_unvisited=args.fill_unvisited,
        fill_radius=args.fill_radius,
        force_fill=args.force_fill,
        y_offset=args.y_offset,
    )


if __name__ == "__main__":
    main()
