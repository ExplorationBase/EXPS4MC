#!/usr/bin/env python3
"""
Exploration World IR — intermediate representation of an EXPS world.

No Minecraft export. Preserves raw fields for unknown data.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from exps_reader import ExpsReader, ChunkData, TERRAIN, encode_world_pos, load_save


@dataclass
class ChunkIR:
    origin_x: int
    origin_z: int
    height: int
    n: int
    block_ids: bytes
    states: bytes
    trail_a: bytes
    trail_b: bytes
    trail_c: bytes
    raw_decompressed: bytes
    index_order: str = "x_fast_y_mid_z_outer"  # lx + 16*y + 16*H*lz (Ghidra)

    def to_jsonable(self) -> dict[str, Any]:
        return {
            "origin_x": self.origin_x,
            "origin_z": self.origin_z,
            "height": self.height,
            "n": self.n,
            "block_ids_len": len(self.block_ids),
            "states_len": len(self.states),
            "trail_a_hex": self.trail_a.hex(),
            "trail_b_hex": self.trail_b.hex(),
            "trail_c_hex": self.trail_c.hex(),
            "raw_len": len(self.raw_decompressed),
            "index_order": self.index_order,
            # full binary kept only in binary export, not JSON by default
        }


@dataclass
class PlayerIR:
    x: float
    y: float
    z: float
    pitch: float
    yaw: float
    float5: float
    float6: float
    raw_floats: list[float]


@dataclass
class WorldIR:
    path: str
    version: int
    created_unix: int
    modified_unix: int
    min_x: int
    min_z: int
    max_x: int
    max_z: int
    height: int
    size_param: int
    terrain_type: int
    terrain_name: str
    gen_param1: float
    gen_param2: float
    seed_raw: bytes
    player: PlayerIR
    chunks: dict[tuple[int, int], ChunkIR] = field(default_factory=dict)
    raw_header: bytes = b""
    raw_exp1: bytes = b""
    field_3c: int = 0
    field_44: int = 0
    unknown_notes: list[str] = field(default_factory=list)

    @classmethod
    def from_exps(cls, path: str | Path) -> "WorldIR":
        path = Path(path)
        data = load_save(path)
        r = ExpsReader(data)
        gh = r.raw_header
        player = PlayerIR(
            x=r.floats_4c[0],
            y=r.floats_4c[1],
            z=r.floats_4c[2],
            pitch=r.floats_4c[3],
            yaw=r.floats_4c[4],
            float5=r.floats_4c[5],
            float6=r.floats_4c[6],
            raw_floats=list(r.floats_4c),
        )
        world = cls(
            path=str(path),
            version=r.version,
            created_unix=r.ctime,
            modified_unix=r.mtime,
            min_x=r.min_x,
            min_z=r.min_z,
            max_x=r.max_x,
            max_z=r.max_z,
            height=r.size_param,
            size_param=r.size_param,
            terrain_type=r.terrain_type,
            terrain_name=TERRAIN.get(r.terrain_type, f"unknown({r.terrain_type})"),
            gen_param1=r.gen_param1,
            gen_param2=r.gen_param2,
            seed_raw=bytes(r.field_34),
            player=player,
            raw_header=bytes(gh),
            raw_exp1=data[:0x1C],
            field_3c=r.field_3c,
            field_44=r.field_44,
            unknown_notes=[
                "EntityPlayer::Save/Load are empty stubs (no inventory/entities in game)",
                "Chunk XZ column order (lx vs lz) not fully proven",
                "trail_a/b/c semantics unknown (persisted, not recomputed)",
                "GH+0x04/0x3C/0x44/0x60/0x64 semantics unknown (stored raw)",
            ],
        )
        for x, z, hdr, dec, start in r.iter_chunks():
            cd = ChunkData.from_bytes(dec, height=r.size_param)
            key = (x // 16, z // 16)
            world.chunks[key] = ChunkIR(
                origin_x=x,
                origin_z=z,
                height=cd.height,
                n=cd.n,
                block_ids=cd.block_ids,
                states=cd.states,
                trail_a=cd.trail_a,
                trail_b=cd.trail_b,
                trail_c=cd.trail_c,
                raw_decompressed=cd.raw,
            )
        return world

    def summary(self) -> str:
        p = self.player
        lines = [
            f"WorldIR: {self.path}",
            f"  version={self.version} terrain={self.terrain_type} ({self.terrain_name})",
            f"  bounds=({self.min_x},{self.min_z})..({self.max_x},{self.max_z}) height={self.height}",
            f"  gen=({self.gen_param1:.4f}, {self.gen_param2:.4f}) seed_raw={self.seed_raw.hex()}",
            f"  player=({p.x:.2f}, {p.y:.2f}, {p.z:.2f}) pitch={p.pitch:.2f} yaw={p.yaw:.2f} f6={p.float6:.3f}",
            f"  chunks={len(self.chunks)}",
        ]
        return "\n".join(lines)

    def to_jsonable(self, include_chunk_binary: bool = False) -> dict[str, Any]:
        chunks = {}
        for (cx, cz), ch in sorted(self.chunks.items()):
            entry = ch.to_jsonable()
            if include_chunk_binary:
                entry["block_ids_hex"] = ch.block_ids.hex()
                entry["states_hex"] = ch.states.hex()
            chunks[f"{cx},{cz}"] = entry
        return {
            "path": self.path,
            "version": self.version,
            "created_unix": self.created_unix,
            "modified_unix": self.modified_unix,
            "bounds": {
                "min_x": self.min_x,
                "min_z": self.min_z,
                "max_x": self.max_x,
                "max_z": self.max_z,
                "height": self.height,
            },
            "generator": {
                "terrain_type": self.terrain_type,
                "terrain_name": self.terrain_name,
                "param1": self.gen_param1,
                "param2": self.gen_param2,
                "seed_raw_hex": self.seed_raw.hex(),
            },
            "player": asdict(self.player),
            "chunks": chunks,
            "raw_header_hex": self.raw_header.hex(),
            "unknown_notes": self.unknown_notes,
        }


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Build World IR from EXPS")
    ap.add_argument("path", type=Path)
    ap.add_argument("--json", type=Path, help="Write JSON summary (no full binary)")
    args = ap.parse_args()
    w = WorldIR.from_exps(args.path)
    print(w.summary())
    if args.json:
        args.json.write_text(json.dumps(w.to_jsonable(), indent=2))
        print(f"Wrote {args.json}")


if __name__ == "__main__":
    main()
