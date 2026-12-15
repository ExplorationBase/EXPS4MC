// From Kilopenblocks (Apache-2.0, see LICENSE.md). Modified for the converter: unchanged; builds against the GridData.h stand-in.
#pragma once
#include "GridData.h"
#include "Noise.h"
#include <cstdint>
#include <cstring>

// Raw cell window used by terrain generators (index = x + y*sizeX + z*sizeX*sizeY)
struct GridRegion {
    int sizeX = 0, sizeY = 0, sizeZ = 0, zStride = 0;
    unsigned char* types = nullptr;
    unsigned short* states = nullptr;
    int Index(int x, int y, int z) const { return x + y * sizeX + z * zStride; }
    void FillCells(int x0, int y0, int z0, int x1, int y1, int z1, unsigned char type);
    void FillState(int x0, int y0, int z0, int x1, int y1, int z1, unsigned short state);
};

// Cursor over one 16×16 column
struct GridDataEdit {
    unsigned char* types = nullptr;
    unsigned short* states = nullptr;
    int sizeY = 0, base = 0, row = 0, yStride = 0, zStride = 0;
    void Init(GridRegion& grid, int chunkX, int chunkZ);
    void SetY(int y) { row = base + y * yStride; }
    int Index(int x, int z) const { return row + x + z * zStride; }
};

bool CheckTreePosition(GridDataEdit& edit, int x, int y, int z, int treeType, int height, int bits);
bool BuildTree(GridDataEdit& edit, int x, int y, int z, int treeType, int height, int bits,
               unsigned char wood);

class TerrainGenerator {
public:
    virtual ~TerrainGenerator() {}
    virtual void Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ) = 0;
    virtual bool GetStartPosition(int& x, int& y, int& z) = 0;
    virtual int GetGroundLevel(int x, int z) = 0;

    // Host adapter: fill GridData world-space AABB by 16×16 columns
    void GenerateRange(GridData& g, int x0, int z0, int x1, int z1);
};

class TerrainGeneratorFlat : public TerrainGenerator {
public:
    void Init(GridRegion& grid, int minLevel, int maxLevel, long long seed, float level);
    void Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ) override;
    bool GetStartPosition(int& x, int& y, int& z) override;
    int GetGroundLevel(int x, int z) override;
    // convenience for Game
    void Init(GridData& grid, int64_t seed, float levelSlider = 0.5f);
    void Generate(GridData& grid, int x0, int z0, int x1, int z1);
private:
    int groundLevel_ = 0;
};

class TerrainGeneratorTest : public TerrainGenerator {
public:
    void Init(GridRegion& grid, int minLevel, int maxLevel, long long seed, float level,
              float flyingBlocks);
    void Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ) override;
    bool GetStartPosition(int& x, int& y, int& z) override;
    int GetGroundLevel(int x, int z) override;
    void Init(GridData& grid, int64_t seed, float levelSlider = 0.5f, float flying = 0.5f);
    void Generate(GridData& grid, int x0, int z0, int x1, int z1);
private:
    unsigned int RandomInt(int range);
    int groundLevel_ = 0, startX_ = 0, startZ_ = 0, flyingBlocks_ = 0;
    Random random_;
};

class TerrainGeneratorEarth : public TerrainGenerator {
public:
    TerrainGeneratorEarth();
    void Init(GridRegion& grid, long long seed);
    void Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ) override;
    bool GetStartPosition(int& x, int& y, int& z) override;
    int GetGroundLevel(int x, int z) override;
    bool AddLiquidSource(GridRegion& grid, int x, int y, int z, GridData::LiquidType type);
    void Slice(float* out, int x, int layer, int z);
    void Init(GridData& grid, int64_t seed);
    void Generate(GridData& grid, int x0, int z0, int x1, int z1);
private:
    void GenerateTerrainShape(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ);
    void AddGrassAndWater(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ);
    int GetPositionCost(int x, int y, int z);
    void FindStartPosition(int worldX, int worldZ);
    bool AddTree(int x, int z);
    void AddFlowers(int x, int z, unsigned char type);
    void AddMushrooms(int x, int z, unsigned char type);
    Random random_;
    Noise shapeNoise_, lowNoise_, highNoise_, sandNoise_;
    float layerScale_ = 1.f, shapeYScale_ = 0.f;
    int sizeY_ = 0, layers_ = 0, seaLevel_ = 0, cacheX_ = 0, cacheZ_ = 0;
    GridDataEdit edit_;
    unsigned char groundLevel_[256]{}, lowestAir_[256]{};
    int bestCost_ = 0x7fffffff, startX_ = 0, startY_ = 0, startZ_ = 0;
};

class TerrainGeneratorShore : public TerrainGenerator {
public:
    TerrainGeneratorShore();
    void Init(GridRegion& grid, long long seed);
    void Generate(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ) override;
    bool GetStartPosition(int& x, int& y, int& z) override;
    int GetGroundLevel(int x, int z) override;
    void Init(GridData& grid, int64_t seed);
    void Generate(GridData& grid, int x0, int z0, int x1, int z1);
private:
    void GenerateTerrainShape(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ);
    void AddGrassAndWater(GridRegion& grid, int chunkX, int chunkZ, int worldX, int worldZ);
    int GetPositionCost(int x, int y, int z);
    void FindStartPosition(int worldX, int worldZ);
    bool AddTree(int x, int z, bool big);
    void AddFlowers(int x, int z, unsigned char type);
    void AddMushrooms(int x, int z, unsigned char type);
    void AddTallGrass(int x, int z);
    void AddStructure(int x, int y, int z, const unsigned short* data, unsigned int bytes);
    Random random_;
    Noise shapeNoise_, lowNoise_, highNoise_, sandNoise_;
    float layerScale_ = 1.f, shapeYScale_ = 0.f;
    int sizeY_ = 0, layers_ = 0, seaLevel_ = 0;
    GridDataEdit edit_;
    unsigned char groundLevel_[256]{}, lowestAir_[256]{};
    int bestCost_ = 0x7fffffff, startX_ = 0, startY_ = 0, startZ_ = 0;
};
