// usage: terraingen <type> <seed> <height> <groundLevel> <flyingBlocks>
// stdin: "worldX worldZ" per chunk; stdout: per chunk H*256 id bytes, then H*512 state bytes
#include <cstdio>
#include <cstdlib>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#ifdef USE_KILOBLOCKS
#include "game/Terrain.h"
using namespace kb;
#else
#include "TerrainGenerator.h"
#endif

int main(int argc, char** argv) {
  if (argc != 6) return 2;
#ifdef _WIN32
  _setmode(_fileno(stdout), _O_BINARY);
#endif
  const int type = std::atoi(argv[1]);
  const long long seed = (long long)std::strtoull(argv[2], nullptr, 10);
  const int h = std::atoi(argv[3]);
  const float ground = (float)std::atof(argv[4]);
  const float flying = (float)std::atof(argv[5]);
  if (h < 16 || h > 256 || h % 16 != 0) return 2;

  std::vector<unsigned char> types(h * 256);
  std::vector<unsigned short> states(h * 256);
  GridRegion region;
  region.sizeX = region.sizeZ = 16;
  region.sizeY = h;
  region.zStride = 16 * h;
  region.types = types.data();
  region.states = states.data();

  static TerrainGeneratorFlat flat;
  static TerrainGeneratorTest test;
  static TerrainGeneratorEarth earth;
  static TerrainGeneratorShore shore;
  TerrainGenerator* gen;
  // same calls as Game::Play
  switch (type) {
    case 0: test.Init(region, 2, 0x2e, seed, ground, flying); gen = &test; break;
    case 1: flat.Init(region, 4, h / 2, seed, ground); gen = &flat; break;
    case 2: earth.Init(region, seed); gen = &earth; break;
    default: shore.Init(region, seed); gen = &shore; break;
  }
  int x, z;
  while (std::scanf("%d %d", &x, &z) == 2) {
    types.assign(types.size(), 0);
    states.assign(states.size(), 0);
    gen->Generate(region, 0, 0, x, z);
    std::fwrite(types.data(), 1, types.size(), stdout);
    std::fwrite(states.data(), 2, states.size(), stdout);
  }
  return 0;
}
