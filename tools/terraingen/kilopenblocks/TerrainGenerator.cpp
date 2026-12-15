// From Kilopenblocks (Apache-2.0, see LICENSE.md). Modified for the converter: GridData window adapters removed.
#include <vector>
#include "TerrainGenerator.h"
#include "Noise.h"

#include <cmath>
#include <cstdlib>
#include <cstring>


namespace {

const unsigned char kAir = 0;
const unsigned char kGranite = 3;
const unsigned char kDirt = 7;
const unsigned char kGrass = 8;
const unsigned char kSand = 24;
const unsigned char kTallGrass = 76;
const unsigned char kLeaves1 = 10;
const unsigned char kLeaves1Slope = 119;
const unsigned short kStateWater = 0x2000;

const float kRound = 0.5f;
// test init, the slider value 0.009 forces at least one group
const float kTestFlyingScale = 0.0078125f;
const float kTestFlyingMin = 0.009f;
// bias of Slice, scaled below the middle layer, 1 / (hi - lo) for the blend band
const float kSliceNegScale = 4.0f;
const float kSliceBlendLo = -0.1f;
const float kSliceBlendHi = 0.1f;
const float kSliceBlendScale = 5.0f;
const float kQuarter = 0.25f;
const float kEighth = 0.125f;

// cells the player can stand in
inline bool IsPassable(unsigned char type) {
  return type == 13 || type == 0 || type == 26 || type == 14 || type == 76 || type == 27;
}

inline bool SignBit(float v) { return std::signbit(v); }

// per chunk random state, chunk coordinates use c division
inline unsigned int ChunkState(int seed, int worldX, int worldZ) {
  const int cx = worldX / 16;
  const int cz = worldZ / 16;
  unsigned int v = RandomStep((unsigned int)seed + cx) + cz;
  v = cx + RandomStep(v);
  v = cz + RandomStep(v);
  return RandomStep(v);
}

inline int ColumnIndex(int x, int z) {
  return (x & 3) + ((z & 3) + ((x >> 2) + (z & ~3)) * 4) * 4;
}

// shared by flat and test, granite up to level - 2, one dirt layer, grass at level - 1
void FillGroundLayers(GridRegion& grid, int x0, int z0, int level) {
  const int x1 = x0 + 16;
  const int z1 = z0 + 16;
  int dirtBottom = 0;
  int grassBottom = 0;
  if (level >= 3) {
    dirtBottom = level - 2;
    grid.FillCells(x0, 0, z0, x1, dirtBottom, z1, kGranite);
  }
  if (level >= 2) {
    grassBottom = level - 1;
    grid.FillCells(x0, dirtBottom, z0, x1, grassBottom, z1, kDirt);
  }
  if (level >= 1) grid.FillCells(x0, grassBottom, z0, x1, level, z1, kGrass);
  grid.FillCells(x0, level, z0, x1, grid.sizeY, z1, kAir);
  grid.FillState(x0, 0, z0, x1, grid.sizeY, z1, 0);
}

int SliderLevel(int minLevel, int maxLevel, float slider) {
  const int level = (int)((float)(maxLevel - minLevel) * slider + kRound) + minLevel;
  if (level < minLevel) return minLevel;
  if (maxLevel < level) return maxLevel;
  return level;
}

// earth puts sand in [seaLevel - 2, seaLevel + 1], shore everywhere up to seaLevel + 1
// the top cell of each solid run is grass or sand, the next 3 dirt, air becomes water
void AddGrassAndWaterImpl(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ,
                          const Noise& sandNoise, const unsigned char* groundLevel,
                          const unsigned char* lowestAir, int seaLevel, bool earthBand) {
  const int yStride = grid.sizeX;
  const int zStride = grid.sizeY * grid.sizeX;
  unsigned char* const types = grid.types;
  unsigned short* const states = grid.states;

  float sand[25];
  for (int j = 0; j < 5; ++j)
    for (int i = 0; i < 5; ++i)
      sand[j * 5 + i] = sandNoise.GetValue(worldX + i * 4, worldZ + j * 4);

  int blockRowBase = chunkZ * 16 * grid.zStride + chunkX * 16;
  for (int zb = 0; zb < 4; ++zb) {
    for (int xb = 0; xb < 4; ++xb) {
      const float* s = sand + zb * 5 + xb;
      float s0 = s[0];
      float s1 = s[1];
      const float ds0 = s[5] - s0;
      const float ds1 = s[6] - s1;
      int rowBase = blockRowBase + xb * 4;
      for (int zi = 0; zi < 4; ++zi) {
        const int column = (zb * 4 + xb) * 16 + zi * 4;
        float noise = s0;
        for (int xi = 0; xi < 4; ++xi) {
          int y = groundLevel[column + xi];
          const int air = lowestAir[column + xi];
          if (y != 0xff) {
            int index = y * yStride + xi + rowBase;
            int stop = y;
            if (air <= y) stop = air != 0 ? air - 1 : 0;
            unsigned char fill = kDirt;
            unsigned char top = kGrass;
            unsigned char cell = types[index];
            for (;;) {
              bool skipBreakCheck = false;
              if (cell == kAir) {
                index -= yStride;
                --y;
              } else {
                if (y <= seaLevel + 1 && (!earthBand || seaLevel - 2 <= y) && noise > 0.0f) {
                  fill = kSand;
                  top = kSand;
                }
                types[index] = y < seaLevel ? fill : top;
                index -= yStride;
                const int limit = y - 4 < 0 ? 0 : y - 4;
                --y;
                while (limit < y && types[index] != kAir) {
                  types[index] = fill;
                  index -= yStride;
                  --y;
                }
                if (stop < y) {
                  bool reachedStop = false;
                  while (types[index] != kAir) {
                    index -= yStride;
                    --y;
                    if (y == stop) {
                      reachedStop = true;
                      break;
                    }
                  }
                  if (reachedStop) {
                    skipBreakCheck = true;
                  } else {
                    index -= yStride;
                    --y;
                  }
                }
              }
              if (!skipBreakCheck && y < stop) break;
              cell = types[index];
            }
          }
          if (air <= seaLevel) {
            int index = air * yStride + xi + rowBase;
            for (int wy = air; wy <= seaLevel; ++wy) {
              if (types[index] == kAir) states[index] = kStateWater;
              index += yStride;
            }
          }
          noise = noise + (s1 - s0) * kQuarter;
        }
        rowBase += zStride;
        s0 = s0 + ds0 * kQuarter;
        s1 = s1 + ds1 * kQuarter;
      }
    }
    blockRowBase += zStride * 4;
  }
}

// 0 nothing, 1 leaves, 2 leaves with probability 1/4 (consumes bits), 3 trunk,
// 4..15 Leaves 1 Slope with state value - 4
const unsigned char kLeavesWide[49] = {
    0, 0, 0, 0, 0, 0, 0,  0, 0, 9, 1, 11, 0, 0,  0, 10, 1, 1, 1, 10, 0,
    0, 1, 1, 3, 1, 1, 0,  0, 8, 1, 1, 1, 8, 0,   0, 0, 9, 1, 11, 0, 0,
    0, 0, 0, 0, 0, 0, 0};
const unsigned char kLeavesFull[49] = {
    0, 0, 0, 0, 0, 0, 0,  0, 0, 1, 1, 1, 0, 0,   0, 1, 1, 1, 1, 1, 0,
    0, 1, 1, 3, 1, 1, 0,  0, 1, 1, 1, 1, 1, 0,   0, 0, 1, 1, 1, 0, 0,
    0, 0, 0, 0, 0, 0, 0};
const unsigned char kLeavesUpper[49] = {
    0, 0, 0, 0, 0, 0, 0,  0, 0, 5, 1, 7, 0, 0,   0, 6, 1, 1, 1, 6, 0,
    0, 1, 1, 3, 1, 1, 0,  0, 4, 1, 1, 1, 4, 0,   0, 0, 5, 1, 7, 0, 0,
    0, 0, 0, 0, 0, 0, 0};
const unsigned char kLeavesTop[49] = {
    0, 0, 0, 0, 0, 0, 0,  0, 0, 0, 6, 0, 0, 0,   0, 0, 5, 1, 6, 0, 0,
    0, 5, 1, 1, 1, 7, 0,  0, 0, 4, 1, 7, 0, 0,   0, 0, 0, 4, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0};
const unsigned char kShoreLeavesWide[49] = {
    0, 9, 1, 1, 1, 11, 0,  10, 1, 1, 1, 1, 1, 10,  1, 1, 1, 1, 1, 1, 1,
    1, 1, 1, 3, 1, 1, 1,   1, 1, 1, 1, 1, 1, 1,    8, 1, 1, 1, 1, 1, 8,
    0, 9, 1, 1, 1, 11, 0};
const unsigned char kShoreLeavesFull[49] = {
    0, 1, 1, 1, 1, 1, 0,  1, 1, 1, 1, 1, 1, 1,   1, 1, 1, 1, 1, 1, 1,
    1, 1, 1, 3, 1, 1, 1,  1, 1, 1, 1, 1, 1, 1,   1, 1, 1, 1, 1, 1, 1,
    0, 1, 1, 1, 1, 1, 0};
const unsigned char kShoreLeavesUpper[49] = {
    0, 5, 1, 1, 1, 7, 0,  6, 1, 1, 1, 1, 1, 6,   1, 1, 1, 1, 1, 1, 1,
    1, 1, 1, 3, 1, 1, 1,  1, 1, 1, 1, 1, 1, 1,   4, 1, 1, 1, 1, 1, 4,
    0, 5, 1, 1, 1, 7, 0};
const unsigned char kShoreLeavesTop[49] = {
    0, 0, 6, 6, 6, 0, 0,  0, 5, 1, 1, 1, 6, 0,   5, 1, 1, 1, 1, 1, 7,
    5, 1, 1, 1, 1, 1, 7,  5, 1, 1, 1, 1, 1, 7,   0, 4, 1, 1, 1, 7, 0,
    0, 0, 4, 4, 4, 0, 0};

const unsigned char* const kTree4[4] = {kLeavesWide, kLeavesFull, kLeavesUpper, kLeavesTop};
const unsigned char* const kTree5[5] = {kLeavesWide, kLeavesFull, kLeavesFull, kLeavesUpper,
                                        kLeavesTop};
const unsigned char* const kTree6[6] = {kLeavesWide, kLeavesFull,  kLeavesFull,
                                        kLeavesFull, kLeavesUpper, kLeavesTop};
const unsigned char* const kShoreTree6[6] = {kShoreLeavesWide, kShoreLeavesFull,
                                             kShoreLeavesFull, kShoreLeavesFull,
                                             kShoreLeavesUpper, kShoreLeavesTop};

int LeafLayers(int treeType, int height, int bits) {
  if (treeType == 5) {
    if (height <= 6) return 4;
    if (height < 9) return (bits & 1) + 4;
    if (height == 9) return (bits & 1) + 5;
    return 6;
  }
  if (height == 5) return 4;
  return (height > 7) + 5;
}

const unsigned char* const* LeafTable(int treeType, int layers) {
  if (layers == 5) return kTree5;
  if (layers == 6) return treeType == 5 ? kTree6 : kShoreTree6;
  return kTree4;
}

// start hut of the shore world, 5 shorts per cell and placed in chunk (-32, 0)
const unsigned short kShoreHut[1100] = {
    1, 0, 0, 12, 4, 2, 0, 0, 12, 4, 3, 0, 0, 12, 4,
    4, 0, 0, 12, 4, 5, 0, 0, 12, 4, 1, 0, 1, 49, 0,
    2, 0, 1, 21, 4, 3, 0, 1, 21, 4, 4, 0, 1, 21, 4,
    5, 0, 1, 49, 0, 1, 0, 2, 12, 4, 2, 0, 2, 21, 4,
    3, 0, 2, 21, 4, 4, 0, 2, 21, 4, 5, 0, 2, 12, 4,
    1, 0, 3, 12, 4, 2, 0, 3, 21, 4, 3, 0, 3, 21, 4,
    4, 0, 3, 21, 4, 5, 0, 3, 12, 4, 6, 0, 3, 15, 0,
    1, 0, 4, 12, 4, 2, 0, 4, 21, 4, 3, 0, 4, 21, 4,
    4, 0, 4, 21, 4, 5, 0, 4, 12, 4, 1, 0, 5, 12, 4,
    2, 0, 5, 12, 4, 3, 0, 5, 21, 4, 4, 0, 5, 21, 4,
    5, 0, 5, 12, 4, 1, 0, 6, 49, 0, 2, 0, 6, 21, 4,
    3, 0, 6, 21, 4, 4, 0, 6, 21, 4, 5, 0, 6, 49, 0,
    1, 0, 7, 12, 4, 2, 0, 7, 21, 4, 3, 0, 7, 21, 4,
    4, 0, 7, 21, 4, 5, 0, 7, 12, 4, 1, 0, 8, 12, 4,
    2, 0, 8, 21, 4, 3, 0, 8, 21, 4, 4, 0, 8, 21, 4,
    5, 0, 8, 12, 4, 1, 0, 9, 12, 4, 2, 0, 9, 12, 4,
    3, 0, 9, 12, 4, 4, 0, 9, 12, 4, 5, 0, 9, 12, 4,
    1, 1, 0, 51, 0, 2, 1, 0, 46, 0, 3, 1, 0, 46, 0,
    4, 1, 0, 46, 0, 5, 1, 0, 51, 0, 1, 1, 1, 46, 0,
    2, 1, 1, 127, 0, 3, 1, 1, 127, 0, 4, 1, 1, 127, 0,
    5, 1, 1, 46, 0, 0, 1, 2, 82, 10, 2, 1, 2, 109, 2,
    4, 1, 2, 109, 2, 5, 1, 2, 46, 0, 1, 1, 3, 46, 0,
    2, 1, 3, 80, 7, 6, 1, 3, 82, 14, 1, 1, 4, 46, 0,
    2, 1, 4, 109, 2, 4, 1, 4, 39, 1, 5, 1, 4, 46, 0,
    1, 1, 5, 46, 0, 2, 1, 5, 71, 6, 3, 1, 5, 82, 8,
    4, 1, 5, 74, 1, 5, 1, 5, 46, 0, 1, 1, 6, 46, 0,
    2, 1, 6, 106, 2, 3, 1, 6, 71, 8, 4, 1, 6, 74, 3,
    5, 1, 6, 46, 0, 1, 1, 7, 46, 0, 2, 1, 7, 65, 2,
    3, 1, 7, 65, 2, 4, 1, 7, 64, 2, 5, 1, 7, 46, 0,
    1, 1, 8, 46, 0, 2, 1, 8, 65, 2, 3, 1, 8, 65, 2,
    4, 1, 8, 64, 2, 5, 1, 8, 46, 0, 1, 1, 9, 50, 0,
    2, 1, 9, 46, 0, 3, 1, 9, 46, 0, 4, 1, 9, 46, 0,
    5, 1, 9, 50, 0, 4, 1, 10, 15, 2, 1, 2, 0, 11, 0,
    2, 2, 0, 11, 0, 3, 2, 0, 11, 0, 4, 2, 0, 11, 0,
    5, 2, 0, 11, 0, 1, 2, 1, 11, 0, 5, 2, 1, 11, 0,
    0, 2, 2, 79, 10, 5, 2, 2, 46, 0, 6, 2, 2, 69, 0,
    1, 2, 3, 11, 0, 6, 2, 3, 79, 14, 1, 2, 4, 11, 0,
    4, 2, 4, 80, 1, 5, 2, 4, 11, 0, 1, 2, 5, 11, 0,
    2, 2, 5, 71, 6, 3, 2, 5, 82, 8, 5, 2, 5, 11, 0,
    1, 2, 6, 46, 0, 2, 2, 6, 71, 0, 3, 2, 6, 71, 8,
    4, 2, 6, 71, 12, 5, 2, 6, 46, 0, 1, 2, 7, 11, 0,
    5, 2, 7, 11, 0, 1, 2, 8, 11, 0, 5, 2, 8, 11, 0,
    1, 2, 9, 46, 0, 2, 2, 9, 112, 2, 3, 2, 9, 112, 2,
    4, 2, 9, 112, 2, 5, 2, 9, 46, 0, 4, 2, 10, 15, 2,
    1, 3, 0, 11, 0, 2, 3, 0, 11, 0, 3, 3, 0, 11, 0,
    4, 3, 0, 11, 0, 5, 3, 0, 11, 0, 1, 3, 1, 11, 0,
    5, 3, 1, 11, 0, 1, 3, 2, 125, 7, 5, 3, 2, 46, 0,
    1, 3, 3, 46, 0, 5, 3, 3, 46, 0, 1, 3, 4, 46, 0,
    2, 3, 4, 124, 7, 4, 3, 4, 124, 5, 5, 3, 4, 46, 0,
    1, 3, 5, 46, 0, 2, 3, 5, 34, 3, 4, 3, 5, 124, 5,
    5, 3, 5, 46, 0, 1, 3, 6, 46, 0, 2, 3, 6, 45, 0,
    3, 3, 6, 71, 8, 4, 3, 6, 74, 3, 5, 3, 6, 46, 0,
    1, 3, 7, 46, 0, 2, 3, 7, 124, 7, 4, 3, 7, 124, 5,
    5, 3, 7, 46, 0, 1, 3, 8, 46, 0, 2, 3, 8, 124, 7,
    4, 3, 8, 124, 5, 5, 3, 8, 46, 0, 1, 3, 9, 46, 0,
    2, 3, 9, 112, 6, 3, 3, 9, 112, 6, 4, 3, 9, 112, 6,
    5, 3, 9, 46, 0, 4, 3, 10, 15, 2, 1, 4, 0, 125, 2,
    2, 4, 0, 125, 2, 3, 4, 0, 125, 2, 4, 4, 0, 125, 2,
    5, 4, 0, 125, 2, 1, 4, 1, 46, 0, 2, 4, 1, 46, 0,
    3, 4, 1, 46, 0, 4, 4, 1, 46, 0, 5, 4, 1, 46, 0,
    1, 4, 2, 46, 0, 2, 4, 2, 46, 0, 3, 4, 2, 11, 0,
    4, 4, 2, 46, 0, 5, 4, 2, 46, 0, 1, 4, 3, 46, 0,
    2, 4, 3, 46, 0, 3, 4, 3, 11, 0, 4, 4, 3, 46, 0,
    5, 4, 3, 46, 0, 1, 4, 4, 46, 0, 2, 4, 4, 46, 0,
    3, 4, 4, 46, 0, 4, 4, 4, 46, 0, 5, 4, 4, 46, 0,
    1, 4, 5, 46, 0, 2, 4, 5, 46, 0, 3, 4, 5, 46, 0,
    4, 4, 5, 46, 0, 5, 4, 5, 46, 0, 1, 4, 6, 46, 0,
    2, 4, 6, 46, 0, 3, 4, 6, 46, 0, 4, 4, 6, 46, 0,
    5, 4, 6, 46, 0, 1, 4, 7, 46, 0, 2, 4, 7, 46, 0,
    3, 4, 7, 11, 0, 4, 4, 7, 46, 0, 5, 4, 7, 46, 0,
    1, 4, 8, 46, 0, 2, 4, 8, 46, 0, 3, 4, 8, 11, 0,
    4, 4, 8, 46, 0, 5, 4, 8, 46, 0, 1, 4, 9, 50, 0,
    2, 4, 9, 125, 0, 3, 4, 9, 125, 0, 4, 4, 9, 125, 0,
    5, 4, 9, 50, 0,
};

}  // namespace

bool CheckTreePosition(GridDataEdit& edit, int x, int y, int z, int treeType, int height,
                       int bits) {
  const int h = height < 5 ? 5 : height;
  if (y + 1 + h >= edit.sizeY) return false;
  const int layers = LeafLayers(treeType, h, bits);
  edit.SetY(y);
  if ((unsigned int)z >= 16 || (unsigned int)x >= 16) return false;
  const unsigned char ground = edit.types[edit.Index(x, z)];
  if ((unsigned char)(ground - kDirt) >= 2) return false;  // dirt or grass only

  // trunk column must be air, leaves, dirt or grass without water
  const int trunkTop = y + 1 + (h - layers);
  for (int cy = y + 1; cy < trunkTop; ++cy) {
    edit.SetY(cy);
    for (int cz = z - 1; cz <= z + 1; ++cz) {
      for (int cx = x - 1; cx <= x + 1; ++cx) {
        if ((unsigned int)cx >= 16 || (unsigned int)cz >= 16) continue;
        const int index = edit.Index(cx, cz);
        const unsigned char t = edit.types[index];
        const bool ok = t == 0 || t == 7 || t == 8 || t == 10 || t == 20 || t == 119 || t == 120;
        if (!ok || (edit.states[index] & kStateWater)) return false;
      }
    }
  }

  // crown cells must be air, wood, dirt, grass, leaves or slopes
  const unsigned char* const* table = LeafTable(treeType, layers);
  for (int layer = 0; layer < layers; ++layer) {
    const unsigned char* pattern = table[layer];
    edit.SetY(trunkTop + layer);
    for (int cz = z - 3; cz <= z + 3; ++cz) {
      for (int cx = x - 3; cx <= x + 3; ++cx, ++pattern) {
        if (*pattern == 0 || (unsigned int)cx >= 16 || (unsigned int)cz >= 16) continue;
        const int index = edit.Index(cx, cz);
        const unsigned char t = edit.types[index];
        const bool ok = t == 0 || t == 4 || t == 7 || t == 8 || t == 10 || t == 16 || t == 20 ||
                        t == 119 || t == 120;
        if (!ok || (edit.states[index] & kStateWater)) return false;
      }
    }
  }
  return true;
}

bool BuildTree(GridDataEdit& edit, int x, int y, int z, int treeType, int height, int bits,
               unsigned char wood) {
  const int h = height < 5 ? 5 : height;
  if (edit.sizeY <= y + 1 + h) return false;
  const int layers = LeafLayers(treeType, h, bits);
  const int trunkTop = y + 1 + (h - layers);
  const bool inChunk = (unsigned int)z < 16 && (unsigned int)x < 16;
  for (int cy = y + 1; cy < trunkTop; ++cy) {
    edit.SetY(cy);
    if (inChunk) {
      const int index = edit.Index(x, z);
      edit.types[index] = wood;
      edit.states[index] = 0;
    }
  }

  // big shore trees get wood slopes around the top trunk cell
  if (h >= 9 && treeType == 7 && (wood == 16 || wood == 4)) {
    const unsigned char slope = wood == 16 ? 117 : 116;
    struct Root {
      int dx, dz;
      unsigned short state;
    };
    static const Root kRoots[4] = {{-1, 0, 5}, {1, 0, 7}, {0, -1, 6}, {0, 1, 4}};
    for (const Root& root : kRoots) {
      const int cx = x + root.dx;
      const int cz = z + root.dz;
      if ((unsigned int)cz >= 16 || (unsigned int)cx >= 16) continue;
      const int index = edit.Index(cx, cz);
      if (edit.types[index] == 0) {
        edit.types[index] = slope;
        edit.states[index] = root.state;
      }
    }
  }

  const unsigned char* const* table = LeafTable(treeType, layers);
  for (int layer = 0; layer < layers; ++layer) {
    const unsigned char* pattern = table[layer];
    edit.SetY(trunkTop + layer);
    for (int cz = z - 3; cz <= z + 3; ++cz) {
      for (int cx = x - 3; cx <= x + 3; ++cx) {
        const unsigned char value = pattern[(cz - (z - 3)) * 7 + (cx - (x - 3))];
        if (value == 0) continue;
        const bool here = (unsigned int)cx < 16 && (unsigned int)cz < 16;
        if (value == 2) {
          if ((bits & 3) != 0) {
            bits >>= 1;
            continue;
          }
          bits >>= 2;
        } else if (value == 3) {
          if (here) {
            const int index = edit.Index(cx, cz);
            edit.types[index] = wood;
            edit.states[index] = 0;
          }
          continue;
        }
        if (value >= 16 || !here) continue;
        const int index = edit.Index(cx, cz);
        const unsigned char t = edit.types[index];
        if (t != 0 && t != kLeaves1Slope) continue;
        if (value == 1 || value == 2) {
          edit.types[index] = kLeaves1;
          edit.states[index] = 0;
        } else if (value >= 4) {
          edit.types[index] = kLeaves1Slope;
          edit.states[index] = (unsigned short)(value - 4);
        }
      }
    }
  }
  return true;
}

void GridRegion::FillCells(int x0, int y0, int z0, int x1, int y1, int z1, unsigned char type) {
  for (int z = z0; z < z1; ++z)
    for (int y = y0; y < y1; ++y)
      for (int x = x0; x < x1; ++x) types[Index(x, y, z)] = type;
}

void GridRegion::FillState(int x0, int y0, int z0, int x1, int y1, int z1,
                           unsigned short state) {
  for (int z = z0; z < z1; ++z)
    for (int y = y0; y < y1; ++y)
      for (int x = x0; x < x1; ++x) states[Index(x, y, z)] = state;
}

void GridDataEdit::Init(GridRegion& grid, int chunkX, int chunkZ) {
  types = grid.types;
  states = grid.states;
  sizeY = grid.sizeY;
  base = chunkZ * 16 * grid.zStride + chunkX * 16;
  row = base;
  yStride = grid.sizeX;
  zStride = grid.sizeY * grid.sizeX;
}

void TerrainGeneratorFlat::Init(GridRegion& grid, int minLevel, int maxLevel, long long seed,
                                float level) {
  (void)grid;
  (void)seed;
  groundLevel_ = SliderLevel(minLevel, maxLevel, level);
}

void TerrainGeneratorFlat::Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX,
                                    int worldZ) {
  (void)worldX;
  (void)worldZ;
  FillGroundLayers(grid, chunkX * 16, chunkZ * 16, groundLevel_);
}

bool TerrainGeneratorFlat::GetStartPosition(int& x, int& y, int& z) {
  x = 0;
  y = groundLevel_ - 1;
  z = 0;
  return true;
}

int TerrainGeneratorFlat::GetGroundLevel(int x, int z) {
  (void)x;
  (void)z;
  return groundLevel_ - 1;
}

void TerrainGeneratorTest::Init(GridRegion& grid, int minLevel, int maxLevel, long long seed,
                                float level, float flyingBlocks) {
  groundLevel_ = SliderLevel(minLevel, maxLevel, level);
  startX_ = grid.sizeX / 2;
  startZ_ = grid.sizeZ / 2;
  flyingBlocks_ =
      (int)((float)((grid.sizeY - groundLevel_) * 256) * flyingBlocks * kTestFlyingScale);
  if (flyingBlocks_ < 1 && kTestFlyingMin <= flyingBlocks) flyingBlocks_ = 1;
  random_.SetSeed(seed);
}

unsigned int TerrainGeneratorTest::RandomInt(int range) {
  return random_.Next15() % (unsigned int)range;
}

void TerrainGeneratorTest::Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX,
                                    int worldZ) {
  const int x0 = chunkX * 16;
  const int z0 = chunkZ * 16;
  const int level = groundLevel_;
  const int freeHeight = grid.sizeY - level;
  FillGroundLayers(grid, x0, z0, level);

  if (freeHeight != 0 && flyingBlocks_ != 0) {
    unsigned int v = worldZ + RandomStep(worldX + (unsigned int)random_.seed);
    v = worldX + RandomStep(v);
    v = worldZ + RandomStep(v);
    random_.state = RandomStep(v);
    static const unsigned char kBlocks[5] = {1, 2, 23, 4, 6};
    for (int i = 0; i < flyingBlocks_; ++i) {
      for (int b = 0; b < 5; ++b) {
        const int dz = (int)RandomInt(16);
        const int dy = (int)RandomInt(freeHeight);
        const int dx = (int)RandomInt(16);
        grid.types[dx + x0 + (dz + z0) * grid.zStride + (dy + level) * grid.sizeX] = kBlocks[b];
      }
    }
  }

  // clear a 3 x 3 x 2 hole at the start position, in the 4 chunks around it
  if ((startX_ == worldX || startX_ == worldX + 16) &&
      (startZ_ == worldZ || startZ_ == worldZ + 16)) {
    for (int z = startZ_ - 1; z <= startZ_ + 1; ++z) {
      if (z < worldZ || z > worldZ + 15) continue;
      for (int x = startX_ - 1; x <= startX_ + 1; ++x) {
        if (x < worldX || x > worldX + 15) continue;
        const int cx = x0 + x - worldX;
        const int cz = z0 + z - worldZ;
        grid.FillCells(cx, level, cz, cx + 1, level + 2, cz + 1, kAir);
      }
    }
  }
}

bool TerrainGeneratorTest::GetStartPosition(int& x, int& y, int& z) {
  x = startX_;
  y = groundLevel_ - 1;
  z = startZ_;
  return true;
}

int TerrainGeneratorTest::GetGroundLevel(int x, int z) {
  (void)x;
  (void)z;
  return groundLevel_ - 1;
}

TerrainGeneratorEarth::TerrainGeneratorEarth()
    : layerScale_(1.0f),
      shapeYScale_(0.0f),
      sizeY_(0),
      layers_(0),
      seaLevel_(0),
      cacheX_(0),
      cacheZ_(0),
      bestCost_(0x7fffffff),
      startX_(0),
      startY_(0),
      startZ_(0) {
  memset(groundLevel_, 0, sizeof(groundLevel_));
  memset(lowestAir_, 0, sizeof(lowestAir_));
}

void TerrainGeneratorEarth::Init(GridRegion& grid, long long seed) {
  // Ghidra TerrainGeneratorEarth::Init @ 0x... — shape scale 0.04995 (not 0.0999 Shore-era)
  random_.SetSeed(seed);
  shapeNoise_.Init(random_, 6, 0.5f, 2.0f, 0.04995f);
  lowNoise_.Init(random_, 6, 0.5f, 2.0f, 0.021f);
  highNoise_.Init(random_, 6, 0.5f, 2.0f, 0.021f);
  sandNoise_.Init(random_, 4, 0.5f, 2.0f, 0.0187f);
  layerScale_ = 0.26785f;
  shapeYScale_ = 0.5f;
  sizeY_ = grid.sizeY;
  bestCost_ = 0x7fffffff;
  startX_ = 0;
  startZ_ = 0;
  layers_ = sizeY_ / 8;
  startY_ = sizeY_ - 1;
  seaLevel_ = sizeY_ / 2 - 1;
}

bool TerrainGeneratorEarth::GetStartPosition(int& x, int& y, int& z) {
  x = startX_;
  y = startY_;
  z = startZ_;
  return bestCost_ != 0x7fffffff;
}

int TerrainGeneratorEarth::GetGroundLevel(int x, int z) {
  if (z < 0 || (unsigned int)x > 15 || z > 15) return 0xff;
  return groundLevel_[ColumnIndex(x, z)];
}

// density of a 5 x 5 grid of 4 cell columns at one 8 cell layer, positive is solid
void TerrainGeneratorEarth::Slice(float* out, int x, int layer, int z) {
  float bias = (float)(layer - layers_ / 2) * layerScale_;
  if (bias < 0.0f) bias = bias * kSliceNegScale;
  for (int j = 0; j < 5; ++j, ++z) {
    for (int i = 0; i < 5; ++i) {
      const int cx = x + i;
      float v = shapeNoise_.GetValue((float)cx, (float)layer * shapeYScale_, (float)z);
      if (v < kSliceBlendLo) {
        v = lowNoise_.GetValue(cx, layer, z);
      } else if (kSliceBlendHi < v) {
        v = highNoise_.GetValue(cx, layer, z);
      } else {
        const float lo = lowNoise_.GetValue(cx, layer, z);
        const float hi = highNoise_.GetValue(cx, layer, z);
        v = (hi - lo) * ((v + kSliceBlendHi) * kSliceBlendScale) + lo;
      }
      *out++ = v - bias;
    }
  }
}

// trilinear interpolation of the slices, also records the top solid and lowest air cell
void TerrainGeneratorEarth::GenerateTerrainShape(GridRegion& grid, int chunkX, int chunkZ,
                                                 int worldX, int worldZ) {
  float sliceA[25];
  float sliceB[25];
  float* prev = sliceA;
  float* next = sliceB;
  const int sliceX = worldX / 4;
  const int sliceZ = worldZ / 4;
  Slice(prev, sliceX, 0, sliceZ);
  memset(groundLevel_, 0xff, sizeof(groundLevel_));
  memset(lowestAir_, 0xff, sizeof(lowestAir_));
  const int yStride = grid.sizeX;
  if (layers_ < 1) return;
  const int zStride = grid.sizeY * yStride;

  unsigned char bottom = 0;
  unsigned char top = 7;
  unsigned char* layerBase = grid.types + chunkZ * 16 * grid.zStride + chunkX * 16;
  int layer = 0;
  for (;;) {
    ++layer;
    Slice(next, sliceX, layer, sliceZ);
    for (int zb = 0; zb < 4; ++zb) {
      for (int xb = 0; xb < 4; ++xb) {
        const float* p = prev + zb * 5 + xb;
        const float* n = next + zb * 5 + xb;
        unsigned char* const level = groundLevel_ + zb * 64 + xb * 16;
        unsigned char* const air = lowestAir_ + zb * 64 + xb * 16;
        unsigned char* cells = layerBase + zb * 4 * zStride + xb * 4;
        float p00 = p[0];
        float p10 = p[1];
        float n00 = n[0];
        float n10 = n[1];
        const float p01 = p[5];
        const float p11 = p[6];
        const float n01 = n[5];
        const float n11 = n[6];
        const bool anyNeg = SignBit(p00) || SignBit(p10) || SignBit(p01) || SignBit(p11) ||
                            SignBit(n00) || SignBit(n10) || SignBit(n01) || SignBit(n11);
        const bool allNeg = SignBit(p00) && SignBit(p10) && SignBit(p01) && SignBit(p11) &&
                            SignBit(n00) && SignBit(n10) && SignBit(n01) && SignBit(n11);
        if (anyNeg && !allNeg) {
          const float dp0 = p01 - p00;
          const float dp1 = p11 - p10;
          const float dn0 = n01 - n00;
          const float dn1 = n11 - n10;
          for (int zi = 0; zi < 4; ++zi) {
            unsigned char* const rowLevel = level + zi * 4;
            unsigned char* const rowAir = air + zi * 4;
            const bool rowAnyNeg = SignBit(p00) || SignBit(p10) || SignBit(n00) || SignBit(n10);
            const bool rowAllNeg = SignBit(p00) && SignBit(p10) && SignBit(n00) && SignBit(n10);
            if (rowAnyNeg && !rowAllNeg) {
              float a = p00;
              float b = n00;
              for (int xi = 0; xi < 4; ++xi) {
                unsigned char* column = cells + xi;
                if (SignBit(a) != SignBit(b)) {
                  // the surface crosses this 8 cell column, step the density per cell
                  const float step = (b - a) * kEighth;
                  float v = a;
                  int k = 1;
                  if (0.0f < a) {
                    column[0] = kGranite;
                    for (;;) {
                      v = v + step;
                      if (0.0f < v) {
                        column[k * yStride] = kGranite;
                        if (++k == 8) {
                          rowLevel[xi] = (unsigned char)(bottom + 7);
                          break;
                        }
                        continue;
                      }
                      rowLevel[xi] = (unsigned char)(bottom + k - 1);
                      if (rowAir[xi] == 0xff) rowAir[xi] = (unsigned char)(bottom + k);
                      for (; k < 8; ++k) column[k * yStride] = kAir;
                      break;
                    }
                  } else {
                    if (rowAir[xi] == 0xff) rowAir[xi] = bottom;
                    column[0] = kAir;
                    for (;;) {
                      v = v + step;
                      if (v <= 0.0f) {
                        column[k * yStride] = kAir;
                        if (++k == 8) break;
                        continue;
                      }
                      for (; k < 8; ++k) column[k * yStride] = kGranite;
                      rowLevel[xi] = top;
                      break;
                    }
                  }
                } else {
                  unsigned char fill;
                  if (SignBit(a)) {
                    fill = kAir;
                    if (rowAir[xi] == 0xff) rowAir[xi] = bottom;
                  } else {
                    fill = kGranite;
                    rowLevel[xi] = top;
                  }
                  for (int k = 0; k < 8; ++k) column[k * yStride] = fill;
                }
                a = a + kQuarter * (p10 - p00);
                b = b + kQuarter * (n10 - n00);
              }
            } else {
              unsigned char fill;
              if (rowAllNeg) {
                for (int xi = 0; xi < 4; ++xi)
                  if (rowAir[xi] == 0xff) rowAir[xi] = bottom;
                fill = kAir;
              } else {
                fill = kGranite;
                for (int xi = 0; xi < 4; ++xi) rowLevel[xi] = top;
              }
              for (int xi = 0; xi < 4; ++xi)
                for (int k = 0; k < 8; ++k) cells[xi + k * yStride] = fill;
            }
            n10 = n10 + kQuarter * dn1;
            cells += zStride;
            p00 = p00 + kQuarter * dp0;
            p10 = p10 + kQuarter * dp1;
            n00 = n00 + kQuarter * dn0;
          }
        } else {
          unsigned char fill;
          if (allNeg) {
            for (int i = 0; i < 16; ++i)
              if (air[i] == 0xff) air[i] = bottom;
            fill = kAir;
          } else {
            for (int i = 0; i < 16; ++i) level[i] = top;
            fill = kGranite;
          }
          for (int zi = 0; zi < 4; ++zi) {
            for (int xi = 0; xi < 4; ++xi)
              for (int k = 0; k < 8; ++k) cells[xi + k * yStride] = fill;
            cells += zStride;
          }
        }
      }
    }
    top = (unsigned char)(top + 8);
    bottom = (unsigned char)(bottom + 8);
    layerBase += yStride * 8;
    if (layers_ <= layer) return;
    float* t = prev;
    prev = next;
    next = t;
  }
}

void TerrainGeneratorEarth::AddGrassAndWater(GridRegion& grid, int chunkX, int chunkZ,
                                             int worldX, int worldZ) {
  AddGrassAndWaterImpl(grid, chunkX, chunkZ, worldX, worldZ, sandNoise_, groundLevel_,
                       lowestAir_, seaLevel_, true);
}

// 0 = the neighbour column top is at height y, up to 2 = blocked or 2 cells difference
int TerrainGeneratorEarth::GetPositionCost(int x, int y, int z) {
  int level = GetGroundLevel(x, z);
  if (level == 0xff) return 2;
  int scan = level + 1;
  if (scan < sizeY_ && (unsigned int)z < 16 && (unsigned int)x < 16) {
    for (;;) {
      edit_.SetY(scan);
      if (IsPassable(edit_.types[edit_.Index(x, z)])) break;
      level = scan;
      if (y + 1 < scan) break;
      ++scan;
    }
  } else if (scan < sizeY_) {
    edit_.SetY(scan);
  }
  const int diff = std::abs(level - y);
  return diff < 3 ? diff : 2;
}

// looks for a 1 x 2 x 2 free spot on dry ground with the flattest surroundings, ties are
// broken by the distance to world (0, 0), only the 4 chunks around the origin are scanned
void TerrainGeneratorEarth::FindStartPosition(int worldX, int worldZ) {
  for (int z0 = 0; z0 < 15; ++z0) {
    const int z = z0 + 1;
    const int candidateZ = worldZ + z;
    for (int x = 0; x < 16; ++x) {
      const int level = GetGroundLevel(x, z);
      if (level == 0xff || level + 2 >= sizeY_) continue;
      const int y = seaLevel_ <= level ? level : seaLevel_;
      bool free = true;
      for (int cy = y + 1; cy < y + 3; ++cy) {
        edit_.SetY(cy);
        const unsigned char here = edit_.types[edit_.Index(x, z)];
        const unsigned char behind = edit_.types[edit_.Index(x, z0)];
        if (cy == y + 1) {
          if (!IsPassable(here) || !IsPassable(behind)) {
            free = false;
            break;
          }
        } else if (here != kAir || behind != kAir) {
          free = false;
          break;
        }
        if ((edit_.states[edit_.Index(x, z)] & kStateWater) ||
            (edit_.states[edit_.Index(x, z0)] & kStateWater)) {
          free = false;
          break;
        }
      }
      if (!free) continue;
      const int cost = GetPositionCost(x - 1, y, z0) + GetPositionCost(x, y, z0) +
                       GetPositionCost(x + 1, y, z0) + GetPositionCost(x - 1, y, z) +
                       GetPositionCost(x + 1, y, z) + GetPositionCost(x - 1, y, z + 1) +
                       GetPositionCost(x, y, z + 1) + GetPositionCost(x + 1, y, z + 1);
      const int candidateX = worldX + x;
      if (cost < bestCost_ ||
          (cost == bestCost_ && candidateX * candidateX + candidateZ * candidateZ <
                                    startX_ * startX_ + startZ_ * startZ_)) {
        startX_ = candidateX;
        bestCost_ = cost;
        startY_ = y;
        startZ_ = candidateZ;
      }
    }
  }
}


// ---------------------------------------------------------------------------
// Original 1.3.3 Earth trees (Ghidra CheckTreePosition @ 0xea290 / BuildTree @ 0xea610)
// 4×5×5 canopy, height=(rng>>16&3)+5, mask 0x180781, sparse leaf code 20.
// Shore keeps the 2.0 7×7 treeType=7 tables above.
// ---------------------------------------------------------------------------
static const unsigned char kEarthTreePattern[4][5][5] = {
    {
        {0, 10, 10, 10, 0},
        {10, 10, 10, 10, 10},
        {10, 10, 4, 10, 10},
        {10, 10, 10, 10, 10},
        {0, 10, 10, 10, 0},
    },
    {
        {0, 10, 10, 10, 0},
        {10, 10, 10, 10, 10},
        {10, 10, 4, 10, 10},
        {10, 10, 10, 10, 10},
        {0, 10, 10, 10, 0},
    },
    {
        {0, 20, 10, 20, 0},
        {20, 10, 10, 10, 20},
        {10, 10, 4, 10, 10},
        {20, 10, 10, 10, 20},
        {0, 20, 10, 20, 0},
    },
    {
        {0, 0, 0, 0, 0},
        {0, 0, 10, 0, 0},
        {0, 10, 10, 10, 0},
        {0, 0, 10, 0, 0},
        {0, 0, 0, 0, 0},
    },
};

static bool EarthCellBlocksTree(GridDataEdit& edit, int x, int y, int z) {
  if ((unsigned)x >= 16 || (unsigned)z >= 16) return false;
  if (y < 0 || y >= edit.sizeY) return true;
  edit.SetY(y);
  const int index = edit.Index(x, z);
  const unsigned char type = edit.types[index];
  if (type > 0x14) return true;
  if (((1u << (type & 0x1f)) & 0x180781u) == 0) return true;
  if (edit.states[index] & 0x2000) return true;
  return false;
}

static bool CheckTreePositionEarth(GridDataEdit& edit, int x, int y, int z, int height) {
  // Binary @ 0xea290 — ground Dirt/Grass, 3×3 trunk column clear, canopy clear
  if (height < 5) height = 5;
  if (y < 0 || y + 1 + height >= edit.sizeY) return false;
  if ((unsigned)x >= 16 || (unsigned)z >= 16) return false;
  edit.SetY(y);
  const unsigned char ground = edit.types[edit.Index(x, z)];
  if (ground != 7 && ground != 8) return false; // Dirt / Grass
  // Trunk column 3×3 from y+1 .. y+height-4
  const int trunkTop = y + height - 3; // first canopy layer
  for (int yy = y + 1; yy < trunkTop; ++yy) {
    for (int dz = -1; dz <= 1; ++dz)
      for (int dx = -1; dx <= 1; ++dx)
        if (EarthCellBlocksTree(edit, x + dx, yy, z + dz)) return false;
  }
  // Canopy 5×5 × 4 layers
  for (int layer = 0; layer < 4; ++layer) {
    const int yy = trunkTop + layer;
    for (int row = 0; row < 5; ++row) {
      for (int col = 0; col < 5; ++col) {
        if (kEarthTreePattern[layer][row][col] == 0) continue;
        if (EarthCellBlocksTree(edit, x - 2 + col, yy, z - 2 + row)) return false;
      }
    }
  }
  return true;
}

static bool BuildTreeEarth(GridDataEdit& edit, int x, int y, int z, int height, int seedBits,
                           bool birch) {
  // Binary @ 0xea610
  if (height < 5) height = 5;
  if (y + 1 + height >= edit.sizeY) return false;
  const unsigned char wood = birch ? 16 : 4;
  const unsigned char leaves = 10;
  edit.SetY(y);
  if ((unsigned)x < 16 && (unsigned)z < 16) {
    edit.types[edit.Index(x, z)] = 7; // Dirt under trunk
    edit.states[edit.Index(x, z)] = 0;
  }
  const int trunkEnd = y + height - 3; // exclusive
  for (int yy = y + 1; yy < trunkEnd; ++yy) {
    edit.SetY(yy);
    if ((unsigned)x < 16 && (unsigned)z < 16) {
      edit.types[edit.Index(x, z)] = wood;
      edit.states[edit.Index(x, z)] = 0;
    }
  }
  unsigned bits = (unsigned)seedBits;
  const int layerY0 = y + height - 3;
  for (int layer = 0; layer < 4; ++layer) {
    const int yy = layerY0 + layer;
    edit.SetY(yy);
    for (int row = 0; row < 5; ++row) {
      const int zz = z - 2 + row;
      for (int col = 0; col < 5; ++col) {
        const int xx = x - 2 + col;
        const unsigned char pat = kEarthTreePattern[layer][row][col];
        if (pat == 0) continue;
        if ((unsigned)xx >= 16 || (unsigned)zz >= 16) continue;
        const int index = edit.Index(xx, zz);
        if (pat == 4) {
          edit.types[index] = wood;
          edit.states[index] = 0;
          continue;
        }
        if (pat == 20) {
          if ((bits & 3u) == 0) {
            bits >>= 2;
            if (edit.types[index] == 0) {
              edit.types[index] = leaves;
              edit.states[index] = 0;
            }
          } else {
            bits >>= 1;
          }
          continue;
        }
        // 10 and any other non-zero → leaves if air
        if (edit.types[index] == 0) {
          edit.types[index] = leaves;
          edit.states[index] = 0;
        }
      }
    }
  }
  return true;
}

bool TerrainGeneratorEarth::AddTree(int x, int z) {
  // Original 1.3.3 Earth trees — height (rng>>16&3)+5, 5×5×4 canopy (Ghidra 0xea290/0xea610)
  const int level = GetGroundLevel(x, z);
  if (level == 0xff) return false;
  const unsigned int r1 = random_.Next();
  const int height = (int)((r1 >> 16) & 3) + 5;
  const unsigned int r2 = random_.Next();
  const int bits = (int)(r2 >> 16);
  if (!CheckTreePositionEarth(edit_, x, level, z, height)) return false;
  const unsigned int r3 = random_.Next();
  const bool birch = ((r3 >> 16) & 3) == 0;
  return BuildTreeEarth(edit_, x, level, z, height, bits, birch);
}

void TerrainGeneratorEarth::AddFlowers(int x, int z, unsigned char type) {
  const int level = GetGroundLevel(x, z);
  if (level == 0xff) return;
  for (int i = 0; i < 5; ++i) {
    const int px = x - 5 + (int)(random_.Next15() % 11);
    const int pz = z - 5 + (int)(random_.Next15() % 11);
    const int h = GetGroundLevel(px, pz);
    if (h == 0xff || h < level - 4 || level + 5 < h || h + 1 == sizeY_) continue;
    edit_.SetY(h);
    if ((unsigned int)pz >= 16 || (unsigned int)px >= 16) continue;
    if (edit_.types[edit_.Index(px, pz)] != kGrass) continue;
    edit_.SetY(h + 1);
    const int index = edit_.Index(px, pz);
    if (edit_.types[index] == kAir) {
      edit_.types[index] = type;
      edit_.states[index] = 0;
    }
  }
}

void TerrainGeneratorEarth::AddMushrooms(int x, int z, unsigned char type) {
  const int count = (int)((random_.Next() >> 16) & 3);
  for (int i = 0;; ++i) {
    const int px = x - 2 + (int)(random_.Next15() % 5);
    const int pz = z - 2 + (int)(random_.Next15() % 5);
    const int h = GetGroundLevel(px, pz);
    if (h != 0xff && h + 1 != sizeY_) {
      edit_.SetY(h);
      if ((unsigned int)pz < 16 && (unsigned int)px < 16 &&
          edit_.types[edit_.Index(px, pz)] == kGrass) {
        edit_.SetY(h + 1);
        const int index = edit_.Index(px, pz);
        if (edit_.types[index] == kAir) {
          edit_.types[index] = type;
          edit_.states[index] = 0;
        }
      }
    }
    if (count < i + 1) break;
  }
}

void TerrainGeneratorEarth::Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX,
                                     int worldZ) {
  random_.state = ChunkState(random_.seed, worldX, worldZ);
  cacheZ_ = chunkZ * 16;
  cacheX_ = chunkX * 16;
  grid.FillState(cacheX_, 0, cacheZ_, cacheX_ + 16, sizeY_, cacheZ_ + 16, 0);
  GenerateTerrainShape(grid, chunkX, chunkZ, worldX, worldZ);
  AddGrassAndWater(grid, chunkX, chunkZ, worldX, worldZ);
  edit_.Init(grid, chunkX, chunkZ);

  const int trees = (int)(((random_.Next() >> 16) & 0x7fff) % 5);
  for (int i = 0; i <= trees; ++i) {
    const int x = (int)(random_.Next15() % 12) + 2;
    const int z = (int)(random_.Next15() % 12) + 2;
    if (AddTree(x, z) && (random_.Next() & 0xf0000) == 0)
      AddMushrooms(x, z, ((random_.Next() >> 16) & 3) == 0 ? 27 : 26);
  }
  if ((random_.Next() & 0x70000) == 0) {
    for (int i = 0; i < 2; ++i) {
      const unsigned int a = random_.Next();
      const unsigned int b = random_.Next();
      const unsigned int c = random_.Next();
      AddFlowers((c >> 16) & 0xf, (b >> 16) & 0xf, ((a >> 16) & 1) ? 14 : 13);
    }
  }
  if ((worldZ == 0 && worldX == 0) || (worldZ == 0 && worldX == -16) ||
      (worldZ == -16 && (worldX == 0 || worldX == -16)))
    FindStartPosition(worldX, worldZ);
}

bool TerrainGeneratorEarth::AddLiquidSource(GridRegion& grid, int x, int y, int z,
                                            GridData::LiquidType type) {
  edit_.SetY(y + 1);
  if ((unsigned int)z > 15 || (unsigned int)x > 15) return false;
  if (edit_.types[edit_.Index(x, z)] != kGranite) return false;
  edit_.SetY(y - 1);
  if (edit_.types[edit_.Index(x, z)] != kGranite) return false;
  edit_.SetY(y);
  unsigned char* cell = &edit_.types[edit_.Index(x, z)];
  if (*cell != kGranite) return false;
  int solid = 0;
  int open = 0;
  auto test = [&](int nx, int nz) {
    if ((unsigned int)nx < 16 && (unsigned int)nz < 16) {
      const unsigned char t = edit_.types[edit_.Index(nx, nz)];
      if (t == kGranite) ++solid;
      else if (t == kAir) ++open;
    } else {
      ++open;
    }
  };
  test(x + 1, z);
  test(x - 1, z);
  test(x, z + 1);
  test(x, z - 1);
  if (open != 1 || solid != 3) return false;
  *cell = kAir;
  const int index = (z + cacheZ_) * grid.zStride + y * grid.sizeX + x + cacheX_;
  grid.states[index] = type == GridData::LiquidWater ? 0xe000 : 0xc3c0;
  return true;
}

TerrainGeneratorShore::TerrainGeneratorShore()
    : sizeY_(0),
      layers_(0),
      seaLevel_(0),
      bestCost_(0x7fffffff),
      startX_(0),
      startY_(0),
      startZ_(0) {
  memset(groundLevel_, 0, sizeof(groundLevel_));
  memset(lowestAir_, 0, sizeof(lowestAir_));
}

void TerrainGeneratorShore::Init(GridRegion& grid, long long seed) {
  random_.SetSeed(seed);
  sandNoise_.Init(random_, 4, 0.5f, 2.0f, 0.0187f);
  sizeY_ = grid.sizeY;
  bestCost_ = 0x7fffffff;
  startX_ = 0;
  startZ_ = 0;
  layers_ = sizeY_ / 8;
  startY_ = sizeY_ - 1;
  seaLevel_ = sizeY_ / 2 - 1;
}

bool TerrainGeneratorShore::GetStartPosition(int& x, int& y, int& z) {
  x = startX_;
  y = startY_;
  z = startZ_;
  return bestCost_ != 0x7fffffff;
}

int TerrainGeneratorShore::GetGroundLevel(int x, int z) {
  if (z < 0 || (unsigned int)x > 15 || z > 15) return 0xff;
  return groundLevel_[ColumnIndex(x, z)];
}

// flat granite ground rising one cell every 16 cells towards +z, clamped to
// [3 * sizeY/16 - 1, sizeY - 3 * sizeY/16 - 1]
void TerrainGeneratorShore::GenerateTerrainShape(GridRegion& grid, int chunkX, int chunkZ,
                                                 int worldX, int worldZ) {
  (void)worldX;
  const int level = worldZ / 16 + seaLevel_ + (worldZ < 0 ? 1 : 0);
  const int band = sizeY_ / 16;
  const int lowest = band * 3 - 1;
  int clamped = lowest;
  if (lowest <= level) {
    const int highest = sizeY_ - band * 3;
    clamped = level < highest ? level : highest - 1;
  }
  memset(groundLevel_, clamped, sizeof(groundLevel_));
  memset(lowestAir_, clamped, sizeof(lowestAir_));
  const int x0 = chunkX * 16;
  const int z0 = chunkZ * 16;
  grid.FillCells(x0, 0, z0, x0 + 16, clamped + 1, z0 + 16, kGranite);
  grid.FillCells(x0, clamped + 1, z0, x0 + 16, sizeY_, z0 + 16, kAir);
}

void TerrainGeneratorShore::AddGrassAndWater(GridRegion& grid, int chunkX, int chunkZ,
                                             int worldX, int worldZ) {
  AddGrassAndWaterImpl(grid, chunkX, chunkZ, worldX, worldZ, sandNoise_, groundLevel_,
                       lowestAir_, seaLevel_, false);
}

int TerrainGeneratorShore::GetPositionCost(int x, int y, int z) {
  int level = GetGroundLevel(x, z);
  if (level == 0xff) return 2;
  int scan = level + 1;
  if (scan < sizeY_ && (unsigned int)z < 16 && (unsigned int)x < 16) {
    for (;;) {
      edit_.SetY(scan);
      if (IsPassable(edit_.types[edit_.Index(x, z)])) break;
      level = scan;
      if (y + 1 < scan) break;
      ++scan;
    }
  } else if (scan < sizeY_) {
    edit_.SetY(scan);
  }
  const int diff = std::abs(level - y);
  return diff < 3 ? diff : 2;
}

void TerrainGeneratorShore::FindStartPosition(int worldX, int worldZ) {
  for (int z0 = 0; z0 < 15; ++z0) {
    const int z = z0 + 1;
    const int candidateZ = worldZ + z;
    for (int x = 0; x < 16; ++x) {
      const int level = GetGroundLevel(x, z);
      if (level == 0xff || level + 2 >= sizeY_) continue;
      const int y = seaLevel_ <= level ? level : seaLevel_;
      bool free = true;
      for (int cy = y + 1; cy < y + 3; ++cy) {
        edit_.SetY(cy);
        const unsigned char here = edit_.types[edit_.Index(x, z)];
        const unsigned char behind = edit_.types[edit_.Index(x, z0)];
        if (cy == y + 1) {
          if (!IsPassable(here) || !IsPassable(behind)) {
            free = false;
            break;
          }
        } else if (here != kAir || behind != kAir) {
          free = false;
          break;
        }
        if ((edit_.states[edit_.Index(x, z)] & kStateWater) ||
            (edit_.states[edit_.Index(x, z0)] & kStateWater)) {
          free = false;
          break;
        }
      }
      if (!free) continue;
      const int cost = GetPositionCost(x - 1, y, z0) + GetPositionCost(x, y, z0) +
                       GetPositionCost(x + 1, y, z0) + GetPositionCost(x - 1, y, z) +
                       GetPositionCost(x + 1, y, z) + GetPositionCost(x - 1, y, z + 1) +
                       GetPositionCost(x, y, z + 1) + GetPositionCost(x + 1, y, z + 1);
      const int candidateX = worldX + x;
      if (cost < bestCost_ ||
          (cost == bestCost_ && candidateX * candidateX + candidateZ * candidateZ <
                                    startX_ * startX_ + startZ_ * startZ_)) {
        startX_ = candidateX;
        bestCost_ = cost;
        startY_ = y;
        startZ_ = candidateZ;
      }
    }
  }
}

bool TerrainGeneratorShore::AddTree(int x, int z, bool big) {
  const int level = GetGroundLevel(x, z);
  if (level == 0xff) return false;
  const bool inner = (unsigned int)(x - 3) < 10 && 2 < z;
  int height;
  if (z < 13 && inner) {
    const unsigned int r = random_.Next();
    height = big ? (int)(((r >> 16) & 0x7fff) % 6) + 8 : (int)((r >> 16) & 3) + 5;
  } else {
    if (big) random_.Next();
    do {
      height = (int)((random_.Next() >> 16) & 3) + 5;
    } while (height == 8);
  }
  const unsigned int r1 = random_.Next();
  const unsigned int r2 = random_.Next();
  const int bits = (int)(((r2 >> 1) & 0x3fff8000) | ((r1 >> 16) & 0x7fff));
  if (!CheckTreePosition(edit_, x, level, z, 7, height, bits)) return false;
  const unsigned int r = random_.Next();
  return BuildTree(edit_, x, level, z, 7, height, bits, ((r >> 16) & 3) == 0 ? 16 : 4);
}

void TerrainGeneratorShore::AddFlowers(int x, int z, unsigned char type) {
  const int level = GetGroundLevel(x, z);
  if (level == 0xff) return;
  for (int i = 0; i < 5; ++i) {
    const int px = x - 5 + (int)(random_.Next15() % 11);
    const int pz = z - 5 + (int)(random_.Next15() % 11);
    const int h = GetGroundLevel(px, pz);
    if (h == 0xff || h < level - 4 || level + 5 < h || h + 1 == sizeY_) continue;
    edit_.SetY(h);
    if ((unsigned int)pz >= 16 || (unsigned int)px >= 16) continue;
    if (edit_.types[edit_.Index(px, pz)] != kGrass) continue;
    edit_.SetY(h + 1);
    const int index = edit_.Index(px, pz);
    if (edit_.types[index] == kAir) {
      edit_.types[index] = type;
      edit_.states[index] = 0;
    }
  }
}

void TerrainGeneratorShore::AddMushrooms(int x, int z, unsigned char type) {
  const int count = (int)((random_.Next() >> 16) & 3);
  for (int i = 0;; ++i) {
    const int px = x - 2 + (int)(random_.Next15() % 5);
    const int pz = z - 2 + (int)(random_.Next15() % 5);
    const int h = GetGroundLevel(px, pz);
    if (h != 0xff && h + 1 != sizeY_) {
      edit_.SetY(h);
      if ((unsigned int)pz < 16 && (unsigned int)px < 16 &&
          edit_.types[edit_.Index(px, pz)] == kGrass) {
        edit_.SetY(h + 1);
        const int index = edit_.Index(px, pz);
        if (edit_.types[index] == kAir) {
          edit_.types[index] = type;
          edit_.states[index] = 0;
        }
      }
    }
    if (count < i + 1) break;
  }
}

void TerrainGeneratorShore::AddTallGrass(int x, int z) {
  const int count = (int)((random_.Next() >> 16) & 0xf) + 4;
  for (int i = 0;; ++i) {
    const int px = x - 5 + (int)(random_.Next15() % 11);
    const int pz = z - 5 + (int)(random_.Next15() % 11);
    const int h = GetGroundLevel(px, pz);
    if (h != 0xff && h + 1 != sizeY_) {
      edit_.SetY(h);
      if ((unsigned int)pz < 16 && (unsigned int)px < 16) {
        const unsigned char ground = edit_.types[edit_.Index(px, pz)];
        if (ground == kGrass || ground == kSand) {
          edit_.SetY(h + 1);
          const int index = edit_.Index(px, pz);
          if (edit_.types[index] == kAir && (edit_.states[index] & kStateWater) == 0) {
            edit_.types[index] = kTallGrass;
            edit_.states[index] = 0;
          }
        }
      }
    }
    if (count <= i + 1) break;
  }
}

// 5 shorts per cell, dx, dy, dz, type, state
void TerrainGeneratorShore::AddStructure(int x, int y, int z, const unsigned short* data,
                                         unsigned int bytes) {
  for (unsigned int i = 0; i < bytes / 2; i += 5) {
    const unsigned int dx = data[i];
    const unsigned int dy = data[i + 1];
    const unsigned int dz = data[i + 2];
    edit_.SetY((int)dy + y);
    if (dz + z < 16 && dx + x < 16) {
      const int index = edit_.Index((int)(dx + x), (int)(dz + z));
      edit_.types[index] = (unsigned char)data[i + 3];
      edit_.states[index] = data[i + 4];
    }
  }
}

void TerrainGeneratorShore::Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX,
                                     int worldZ) {
  random_.state = ChunkState(random_.seed, worldX, worldZ);
  const int x0 = chunkX * 16;
  const int z0 = chunkZ * 16;
  grid.FillState(x0, 0, z0, x0 + 16, sizeY_, z0 + 16, 0);
  GenerateTerrainShape(grid, chunkX, chunkZ, worldX, worldZ);
  AddGrassAndWater(grid, chunkX, chunkZ, worldX, worldZ);
  edit_.Init(grid, chunkX, chunkZ);

  // the hut goes in chunk (-32, 0), its x < 10 area is kept free of trees
  const bool hutChunk = worldX == -32 && worldZ == 0;
  const int trees = (int)(((random_.Next() >> 16) & 0x7fff) % 5);
  for (int i = 0; i < trees; ++i) {
    const int x = (int)(random_.Next15() % 12) + 2;
    const unsigned int r2 = random_.Next();
    if (hutChunk && x < 10) continue;
    const int z = (int)(((r2 >> 16) & 0x7fff) % 12) + 2;
    const bool big = random_.Next15() % 3 == 0;
    if (!AddTree(x, z, big)) continue;
    if ((random_.Next() & 0xf0000) != 0) continue;
    const unsigned int a = random_.Next();
    const unsigned int b = random_.Next();
    AddTallGrass((b >> 16) & 0xf, (a >> 16) & 0xf);
    AddMushrooms(x, z, ((random_.Next() >> 16) & 3) == 0 ? 27 : 26);
  }
  if ((random_.Next() & 0x70000) == 0) {
    const unsigned int a = random_.Next();
    const unsigned int b = random_.Next();
    AddTallGrass((b >> 16) & 0xf, (a >> 16) & 0xf);
    for (int i = 0; i < 2; ++i) {
      const unsigned int fa = random_.Next();
      const unsigned int fb = random_.Next();
      const unsigned int fc = random_.Next();
      AddFlowers((fc >> 16) & 0xf, (fb >> 16) & 0xf, ((fa >> 16) & 1) ? 14 : 13);
    }
  }
  if (hutChunk) AddStructure(0, seaLevel_ + 1, 1, kShoreHut, sizeof(kShoreHut));
  if ((worldZ == 0 && worldX == 0) || (worldZ == 0 && worldX == -16) ||
      (worldZ == -16 && (worldX == 0 || worldX == -16)))
    FindStartPosition(worldX, worldZ);
}

