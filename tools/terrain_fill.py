"""Regenerate chunks the game never stored, using the helper from build_terraingen.py."""

from __future__ import annotations

import statistics
import subprocess
from pathlib import Path

BATCH = 32
MIN_MATCH = 0.80  # share of columns with identical ground height


def _replace_tree_slopes(ids: bytearray, states: bytearray) -> None:
    """
    Some generator trees use Kiloblocks slopes; in blocks.txt those IDs are
    planks. Leaf slopes (119) become leaves, trunk root slopes are dropped.
    """
    for slope, block in ((119, 10), (116, 0), (117, 0)):
        at = ids.find(slope)
        while at != -1:
            ids[at] = block
            states[at * 2] = 0
            at = ids.find(slope, at + 1)


def _generate(r, exe: Path, coords: list[tuple[int, int]]):
    H = r.size_param
    args = [str(exe.resolve()), str(r.terrain_type), str(r.seed), str(H),
            repr(r.ground_level), repr(r.flying_blocks)]
    request = "".join(f"{x} {z}\n" for x, z in coords).encode("ascii")
    extra = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):  # Windows: no console flash from a GUI app
        extra["creationflags"] = subprocess.CREATE_NO_WINDOW
    out = subprocess.run(args, input=request, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, check=True, **extra).stdout
    size = H * 256
    if len(out) != len(coords) * size * 3:
        raise RuntimeError("terrain helper returned a wrong amount of data")
    for i, (x, z) in enumerate(coords):
        at = i * size * 3
        ids = bytearray(out[at : at + size])
        states = bytearray(out[at + size : at + size * 3])
        _replace_tree_slopes(ids, states)
        yield x, z, bytes(ids), bytes(states)


def _ground(ids: bytes, height: int) -> list[int]:
    """Per column, Y of the highest stone/dirt/grass/sand (ignores trees and water)."""
    natural = {3, 7, 8, 24}
    out = []
    for column in range(256):
        x, z = column & 15, column >> 4
        out.append(next((y for y in range(height - 1, -1, -1)
                         if ids[x + 16 * (y + height * z)] in natural), -1))
    return out


def match_ratio(r, exe: Path, samples: int = 64) -> tuple[float, float]:
    """
    Compare with stored chunks. Returns (median share of columns with the same
    ground height, mean share of equal block IDs ignoring air/air).
    """
    stored = {}
    for x, z, _hdr, dec, _start in r.iter_chunks():
        stored[(x, z)] = dec[: r.size_param * 256]
    if not stored:
        return 0.0, 0.0
    keys = sorted(stored)
    keys = keys[:: max(1, len(keys) // samples)][:samples]
    ground, blocks = [], []
    for x, z, ids, _states in _generate(r, exe, keys):
        mine, theirs = _ground(ids, r.size_param), _ground(stored[(x, z)], r.size_param)
        ground.append(sum(a == b for a, b in zip(mine, theirs)) / 256)
        cells = [(a, b) for a, b in zip(ids, stored[(x, z)]) if a or b]
        blocks.append(sum(a == b for a, b in cells) / len(cells) if cells else 1.0)
    return statistics.median(ground), statistics.fmean(blocks)


def _rank(r, helpers: list[Path]) -> list[tuple[float, float, Path]]:
    """Helpers that run, best match first. Ties keep the given order."""
    scores = []
    for exe in helpers:
        try:
            median, mean = match_ratio(r, exe)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as e:
            print(f"Generator {exe.name} failed, not used: {e}")
            continue
        print(f"Generator {exe.name} matches stored chunks: ground {median:.1%}, blocks {mean:.1%}")
        scores.append((median, mean, exe))
    return sorted(scores, key=lambda s: s[:2], reverse=True)


def unvisited_chunks(r, helpers: list[Path], done: set, *, radius: int = 8,
                     force: bool = False, limit: int | None = None):
    """Yield (cx, cz, block_ids, states) for in-world chunks not in ``done``."""
    ranked = _rank(r, helpers)
    usable = [exe for median, _mean, exe in ranked if force or median >= MIN_MATCH]
    if not usable:
        print("Unvisited chunks NOT generated: no generator matches this save "
              "(--force-fill overrides).")
        return
    print(f"Using {usable[0].name}")
    world = [(cx, cz)
             for cz in range(r.min_z // 16, r.max_z // 16)
             for cx in range(r.min_x // 16, r.max_x // 16)]
    if radius > 0:
        near = {(cx + dx, cz + dz) for cx, cz in done
                for dx in range(-radius, radius + 1)
                for dz in range(-radius, radius + 1)}
        world = [c for c in world if c in near]
    todo = [(cx * 16, cz * 16) for cx, cz in world if (cx, cz) not in done]
    if limit is not None:
        todo = todo[:limit]
    print(f"Generating {len(todo)} unvisited chunks")
    for i in range(0, len(todo), BATCH):
        batch = todo[i : i + BATCH]
        for exe in usable:  # next best one if the preferred generator crashes
            try:
                chunks = list(_generate(r, exe, batch))
                break
            except (RuntimeError, subprocess.CalledProcessError) as e:
                print(f"Generator {exe.name} failed: {e}")
        else:
            print(f"Skipped {len(batch)} chunks")
            continue
        for x, z, ids, states in chunks:
            yield x // 16, z // 16, ids, states
