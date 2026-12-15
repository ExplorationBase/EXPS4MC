#include "Noise.h"
void Random::SetSeed(long long value) {
    const unsigned int lo = (unsigned int)(unsigned long long)value;
    const unsigned int hi = (unsigned int)((unsigned long long)value >> 32);
    const unsigned int mix[6] = {lo, hi, 1u, lo, hi, 1u};
    unsigned int s = 1;
    for (int i = 0; i < 6; ++i) s = RandomStep(s + mix[i]);
    seed = (int)s;
    state = 1;
}

#include <cstring>
#include <algorithm>

// Standard Perlin permutation seed (will be overwritten by Init from Random)
// Original s_DataPattern / s_Perm are runtime-initialized; using classic Ken Perlin table
// as a functional equivalent until exact bytes recovered from runtime or Init disassembly.
static const uint8_t kDefaultPerm[256] = {
  151,160,137,91,90,15,131,13,201,95,96,53,194,233,7,225,140,36,103,30,69,142,
  8,99,37,240,21,10,23,190,6,148,247,120,234,75,0,26,197,62,94,252,219,203,117,
  35,11,32,57,177,33,88,237,149,56,87,174,20,125,136,171,168,68,175,74,165,71,
  134,139,48,27,166,77,146,158,231,83,111,229,122,60,211,133,230,220,105,92,41,
  55,46,245,40,244,102,143,54,65,25,63,161,1,216,80,73,209,76,132,187,208,89,
  18,169,200,196,135,130,116,188,159,86,164,100,109,198,173,186,3,64,52,217,226,
  250,124,123,5,202,38,147,118,126,255,82,85,212,207,206,59,227,47,16,58,17,182,
  189,28,42,223,183,170,213,119,248,152,2,44,154,163,70,221,153,101,155,167,43,
  172,9,129,22,39,253,19,98,108,110,79,113,224,232,178,185,112,104,218,246,97,
  228,251,34,242,193,238,210,144,12,191,179,162,241,81,51,145,235,249,14,239,
  107,49,192,214,31,181,199,106,157,184,84,204,176,115,121,50,45,127,4,150,254,
  138,236,205,93,222,114,67,29,24,72,243,141,128,195,78,66,215,61,156,180
};

uint8_t Noise::s_DataPattern[256];

Noise::Noise() {
    std::memcpy(perm_, kDefaultPerm, 256);
    std::memcpy(perm_ + 256, kDefaultPerm, 256);
    std::memcpy(s_DataPattern, kDefaultPerm, 256);
}

void Noise::Init(Random& random, int octaves, float persistence, float lacunarity, float scale) {
    octaves_ = octaves < 1 ? 1 : octaves;
    persistence_ = persistence;
    lacunarity_ = lacunarity;
    scale_ = scale;
    std::memcpy(perm_, kDefaultPerm, 256);
    for (int i = 0; i < 512; ++i) {
        const unsigned int a = (random.Next() >> 16) & 0xff;
        const unsigned int b = (random.Next() >> 16) & 0xff;
        if (a != b) {
            unsigned char tmp = perm_[a];
            perm_[a] = perm_[b];
            perm_[b] = tmp;
        }
    }
    std::memcpy(perm_ + 256, perm_, 256);
    for (int i = 0; i < 3; ++i)
        offset_[i] = ((float)random.Next15() / 32767.0f - 0.5f) * 100.0f;
}

float Noise::Grad(int hash, float x, float y, float z) const {
    int h = hash & 15;
    float u = h < 8 ? x : y;
    float v = h < 4 ? y : (h == 12 || h == 14 ? x : z);
    return ((h & 1) ? -u : u) + ((h & 2) ? -v : v);
}

float Noise::Noise3(float x, float y, float z) const {
    int X = (int)std::floor(x) & 255;
    int Y = (int)std::floor(y) & 255;
    int Z = (int)std::floor(z) & 255;
    x -= std::floor(x); y -= std::floor(y); z -= std::floor(z);
    float u = Fade(x), v = Fade(y), w = Fade(z);
    int A  = perm_[X] + Y, AA = perm_[A] + Z, AB = perm_[A + 1] + Z;
    int B  = perm_[X + 1] + Y, BA = perm_[B] + Z, BB = perm_[B + 1] + Z;
    float res = 
        (1-w)*((1-v)*((1-u)*Grad(perm_[AA],x,y,z) + u*Grad(perm_[BA],x-1,y,z))
             + v*((1-u)*Grad(perm_[AB],x,y-1,z) + u*Grad(perm_[BB],x-1,y-1,z)))
      + w*((1-v)*((1-u)*Grad(perm_[AA+1],x,y,z-1) + u*Grad(perm_[BA+1],x-1,y,z-1))
             + v*((1-u)*Grad(perm_[AB+1],x,y-1,z-1) + u*Grad(perm_[BB+1],x-1,y-1,z-1)));
    return res;
}

float Noise::GetValue(float x, float y, float z) const {
    float sum = 0.f, frequency = 1.f, amplitude = 1.f;
    for (int i = 0; i < octaves_; ++i) {
        sum += Noise3((x * scale_ + offset_[0]) * frequency,
                      (y * scale_ + offset_[1]) * frequency,
                      (z * scale_ + offset_[2]) * frequency) * amplitude;
        frequency *= lacunarity_;
        amplitude *= persistence_;
    }
    return sum;
}

float Noise::GetValue(float x, float y) const {
    float sum = 0.f, frequency = 1.f, amplitude = 1.f;
    for (int i = 0; i < octaves_; ++i) {
        // 2D via Noise3 with z=0
        sum += Noise3((x * scale_ + offset_[0]) * frequency,
                      (y * scale_ + offset_[1]) * frequency, 0.f) * amplitude;
        frequency *= lacunarity_;
        amplitude *= persistence_;
    }
    return sum;
}

float Noise::GetValue(int x, int y) const {
    return GetValue((float)x, (float)y);
}

float Noise::GetValue(int x, int y, int z) const {
    return GetValue((float)x, (float)y, (float)z);
}

float Noise2D(const unsigned char* table, float x, float y) {
    // Simplified; original uses the supplied table
    Noise n;
    if (table) std::memcpy(n.s_DataPattern, table, 256);
    return n.GetValue(x, y);
}

float Noise3D(const unsigned char* table, float x, float y, float z) {
    Noise n;
    if (table) std::memcpy(n.s_DataPattern, table, 256);
    return n.GetValue(x, y, z);
}

// ---------------------------------------------------------------------------
// PeriodicNoise — ported from kiloblocks / binary (Water/Lava texture effects)
// ---------------------------------------------------------------------------
unsigned char PeriodicNoise::s_Perm[512];

PeriodicNoise::PeriodicNoise() {}

PeriodicNoise::~PeriodicNoise() {
    delete[] pool0_;
    delete[] pool1_;
    delete[] result_;
    pool0_ = pool1_ = result_ = nullptr;
}

void PeriodicNoise::Init(int octaves, int cellSize, int frames, int width, int height) {
    width_ = width;
    height_ = height;
    cellSize_ = cellSize;
    frames_ = frames;
    random_.seed = (int)0xaa6ea656;
    random_.state = 0x6e61b8c6;
    cellsX_ = width / cellSize;
    octaves_ = octaves;
    cellsY_ = height / cellSize;
    invCellsX_ = 1.0f / (float)(width / cellSize);
    invCellsY_ = 1.0f / (float)(height / cellSize);
    invFrames_ = 1.0f / (float)frames;
    for (int i = 0; i < 256; ++i) s_Perm[i] = (unsigned char)i;
    for (int i = 0; i < 256; ++i) {
        const unsigned int j = i + random_.Next15() % (unsigned int)(256 - i);
        const unsigned char t = s_Perm[i];
        s_Perm[i] = s_Perm[j];
        s_Perm[j] = t;
    }
    std::memcpy(s_Perm + 256, s_Perm, 256);
    if (!result_) {
        const int count = width * height;
        result_ = new float[count];
        pool0Slice_ = -1;
        pool0_ = new float[count];
        pool1Slice_ = -1;
        pool1_ = new float[count];
    }
}

static inline float PN_Fade(float t) { return t * t * t * ((t * 6.0f - 15.0f) * t + 10.0f); }
static inline float PN_Lerp(float t, float a, float b) { return (b - a) * t + a; }
static inline float PN_Grad(unsigned char hash, float x, float y, float z) {
    const int h = hash & 15;
    float u = h < 8 ? x : y;
    float v = h < 4 ? y : (h == 12 || h == 14 ? x : z);
    if (h & 1) u = -u;
    if (h & 2) v = -v;
    return u + v;
}

float PeriodicNoise::Noise(float x, float y, float z, int periodX, int periodY) const {
    int ix = (int)x;
    if (x < 0.0f) --ix;
    int iy = (int)y;
    if (y < 0.0f) --iy;
    int iz = (int)z;
    if (z < 0.0f) --iz;
    const int x0 = (ix % periodX) & 255;
    const int x1 = ((ix + 1) % periodX) & 255;
    const int y0 = (iy % periodY) & 255;
    const int y1 = ((iy + 1) % periodY) & 255;
    const int z0 = iz & 255;
    const int z1 = (iz + 1) & 255;
    const float fx = x - (float)ix;
    const float fy = y - (float)iy;
    const float fz = z - (float)iz;
    const float fx1 = fx - 1.0f;
    const float fy1 = fy - 1.0f;
    const float fz1 = fz - 1.0f;
    const float u = PN_Fade(fx);
    const float v = PN_Fade(fy);
    const float w = PN_Fade(fz);
    const unsigned char* p = s_Perm;
    const float n000 = PN_Grad(p[x0 + p[y0 + p[z0]]], fx, fy, fz);
    const float n100 = PN_Grad(p[x1 + p[y0 + p[z0]]], fx1, fy, fz);
    const float a0 = PN_Lerp(u, n000, n100);
    const float n010 = PN_Grad(p[x0 + p[y1 + p[z0]]], fx, fy1, fz);
    const float n110 = PN_Grad(p[x1 + p[y1 + p[z0]]], fx1, fy1, fz);
    const float b0 = PN_Lerp(v, a0, PN_Lerp(u, n010, n110));
    const float n001 = PN_Grad(p[x0 + p[y0 + p[z1]]], fx, fy, fz1);
    const float n101 = PN_Grad(p[x1 + p[y0 + p[z1]]], fx1, fy, fz1);
    const float c0 = PN_Lerp(u, n001, n101);
    const float n011 = PN_Grad(p[x0 + p[y1 + p[z1]]], fx, fy1, fz1);
    const float n111 = PN_Grad(p[x1 + p[y1 + p[z1]]], fx1, fy1, fz1);
    const float b1 = PN_Lerp(v, c0, PN_Lerp(u, n011, n111));
    return PN_Lerp(w, b0, b1) * 0.936f;
}

float PeriodicNoise::GetValue(int x, int y, int t) const {
    const float px = (float)x * invCellsX_;
    const float py = (float)y * invCellsY_;
    const float pt = (float)t * invFrames_;
    float sum = 0.0f;
    float frequency = 1.0f;
    float amplitude = 1.0f;
    int period = cellSize_;
    for (int i = 0; i < octaves_; ++i) {
        const float n = Noise(px * frequency * (float)squizeX_, py * frequency * (float)squizeY_,
                              pt * frequency, squizeX_ * period, squizeY_ * period);
        period = period * lacunarity_;
        sum = sum + n * amplitude;
        frequency = frequency * (float)lacunarity_;
        amplitude = amplitude * persistence_;
    }
    return sum;
}

void PeriodicNoise::GetPool(float* out, int t) const {
    for (int y = 0; y < height_; ++y)
        for (int x = 0; x < width_; ++x) *out++ = GetValue(x, y, t);
}

const float* PeriodicNoise::GetPool(int frame) {
    const int slices = frames_ * 256 / 8;
    const int slice = (frame / 8) % slices;
    const float blend = (float)(frame % 8) * 0.125f;
    const int count = width_ * height_;
    float* current;
    if (pool0Slice_ == slice) {
        current = pool0_;
    } else if (pool1Slice_ == slice) {
        float* t = pool0_;
        pool0_ = pool1_;
        pool1_ = t;
        pool1Slice_ = pool0Slice_;
        pool0Slice_ = slice;
        current = pool0_;
    } else {
        GetPool(pool0_, slice * 8);
        pool0Slice_ = slice;
        current = pool0_;
    }
    if (blend == 0.0f) return current;
    const int next = (slice + 1) % slices;
    if (pool1Slice_ != next) {
        GetPool(pool1_, next * 8);
        pool1Slice_ = next;
    }
    for (int i = 0; i < count; ++i) result_[i] = (pool1_[i] - current[i]) * blend + current[i];
    return result_;
}
