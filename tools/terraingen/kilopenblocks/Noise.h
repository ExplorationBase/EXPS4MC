#pragma once
#include <cstdint>
#include <cmath>

// Observed:
// Noise2D(unsigned char const*, float, float)
// Noise3D(unsigned char const*, float, float, float)
// class Noise { Init(Random&, int, float, float, float); GetValue overloads }
// class PeriodicNoise { s_Perm[512], Init, Noise, GetValue }
// s_DataPattern[256]

// Binary Random — seed mixed via SetSeed; Next returns full state, Next15 high 15 bits
struct Random {
    int seed = 0;
    unsigned int state = 0;
    unsigned int Next() {
        unsigned int x = (unsigned int)seed + state;
        state = (x * 0x343fdu + 0x269ec3u) * x;
        return state;
    }
    unsigned int Next15() { return (Next() >> 16) & 0x7fff; }
    float NextFloat() { return Next15() / 32768.f; }
    int NextInt(int max) { return max > 0 ? (int)(Next15() % (unsigned)max) : 0; }
    void SetSeed(long long value);
};
inline unsigned int RandomStep(unsigned int x) { return (x * 0x343fdu + 0x269ec3u) * x; }

class Noise {
public:
    Noise();
    // Init(Random&, octaves?, freq?, amp?, persistence?)
    void Init(Random& random, int octaves, float persistence, float lacunarity, float scale);
    float GetValue(float x, float y) const;
    float GetValue(float x, float y, float z) const;
    float GetValue(int x, int y) const;
    float GetValue(int x, int y, int z) const;

    static uint8_t s_DataPattern[256]; // observed size 256
private:
    int octaves_ = 4;
    float lacunarity_ = 2.f;
    float scale_ = 1.f;
    float persistence_ = 0.5f;
    float offset_[3] = {0,0,0};
    uint8_t perm_[512]; // working table (filled in Init)
    float Fade(float t) const { return t * t * t * (t * (t * 6.f - 15.f) + 10.f); }
    float Grad(int hash, float x, float y, float z) const;
    float Noise3(float x, float y, float z) const;
};

// Free functions observed
float Noise2D(const unsigned char* table, float x, float y);
float Noise3D(const unsigned char* table, float x, float y, float z);

// Tileable noise; Z is animation time, wraps after frames*256 steps.
// Binary PeriodicNoise used by WaterTextureEffect / LavaTextureEffect.
class PeriodicNoise {
public:
    static unsigned char s_Perm[512];

    PeriodicNoise();
    ~PeriodicNoise();
    void Init(int octaves, int cellSize, int frames, int width, int height);
    float Noise(float x, float y, float z, int periodX, int periodY) const;
    float GetValue(int x, int y, int t) const;
    void GetPool(float* out, int t) const;
    const float* GetPool(int frame);
    void SetSquize(int x, int y) { squizeX_ = x; squizeY_ = y; }
    int GetWidth() const { return width_; }
    int GetHeight() const { return height_; }

private:
    PeriodicNoise(const PeriodicNoise&);
    PeriodicNoise& operator=(const PeriodicNoise&);

    Random random_;
    int pool0Slice_ = -1;
    int pool1Slice_ = -1;
    float* pool0_ = nullptr;
    float* pool1_ = nullptr;
    float* result_ = nullptr;
    int squizeX_ = 1;
    int squizeY_ = 1;
    int cellSize_ = 0;
    int frames_ = 0;
    int width_ = 0;
    int height_ = 0;
    int cellsX_ = 0;
    int cellsY_ = 0;
    int octaves_ = 0;
    int lacunarity_ = 2;
    float persistence_ = 0.5f;
    float invCellsX_ = 0;
    float invCellsY_ = 0;
    float invFrames_ = 0;
};
