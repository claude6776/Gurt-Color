// Frame renderer for exports. Loaded by engine/gurt_engine/native.py. Video in, graded video out, no files, no allocations per frame.
#include "gurt_core.h"
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <thread>
#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif
using namespace gurt;
namespace {
struct Pool {
  std::vector<std::thread> t; std::mutex m; std::condition_variable go, done; const std::function<void(int, int)> *f = nullptr; int count = 0, step = 1, busy = 0; unsigned gen = 0; bool quit = false; std::atomic<int> next{0};
  explicit Pool(int n) { for (int i = 1; i < n; i++) t.emplace_back([this] { unsigned seen = 0; for (;;) { { std::unique_lock<std::mutex> l(m); go.wait(l, [&] { return quit || gen != seen; }); if (quit) return; seen = gen; } run(); { std::lock_guard<std::mutex> l(m); if (!--busy) done.notify_one(); } } }); }
  ~Pool() { { std::lock_guard<std::mutex> l(m); quit = true; } go.notify_all(); for (auto &x : t) x.join(); }
  void run() { for (int i; (i = next.fetch_add(step)) < count;) (*f)(i, std::min(count, i + step)); }
  void par(int n, const std::function<void(int, int)> &fn) { f = &fn; count = n; step = std::max(1, n / (int(t.size() + 1) * 4)); next = 0; { std::lock_guard<std::mutex> l(m); busy = (int)t.size(); gen++; } go.notify_all(); run(); std::unique_lock<std::mutex> l(m); done.wait(l, [&] { return !busy; }); }
};
struct Ctx { Pool pool; Work work; std::vector<float> chroma; explicit Ctx(int n) : pool(n) {} };
Scene scene(int w, int h, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig) {
  Scene s; s.w = w; s.h = h; s.n = n; s.lut = lut; s.mask = mask; s.masks = std::min(masks, (int)MAX_MASKS); s.raster = ras; s.rw = rw; s.rh = rh; memcpy(s.detail, detail, sizeof s.detail); memcpy(s.vig, vig, sizeof s.vig); return s;
}
inline uint32_t mixh(uint32_t x) { x ^= x >> 16; x *= 0x7feb352dU; x ^= x >> 15; x *= 0x846ca68bU; return x ^ (x >> 16); }
// a different, repeatable dot pattern on every frame, so smooth skies don't turn into stripes
inline float noise(int x, int y, uint32_t seed) { uint32_t h = mixh(x * 374761393u + y * 668265263u + seed); return (int)(h & 0xffff) / 65536.f - (int)(h >> 16) / 65536.f; }
}
API int gurt_version() { return 3; }
API void *gurt_new(int threads) { return new Ctx(std::max(1, std::min(threads, 64))); }
API void gurt_free(void *c) { delete (Ctx *)c; }
API void gurt_rgb(void *c, const float *in, float *out, int w, int h, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig, int tri) {
  Ctx &x = *(Ctx *)c; Scene s = scene(w, h, lut, n, mask, masks, ras, rw, rh, detail, vig);
  render(s, x.work, tri, [&](int k, const std::function<void(int, int)> &f) { x.pool.par(k, f); }, [&](int y, float *r) { memcpy(r, in + (size_t)y * w * 3, sizeof(float) * 3 * w); }, [&](int y, const float *r) { memcpy(out + (size_t)y * w * 3, r, sizeof(float) * 3 * w); });
}
// in: full-range Rec.709 planar YUV. inBytes 1 (8-bit) or 2 (16-bit), sub 1 = 4:2:0, 0 = 4:4:4
// out: video-range Rec.709 planar YUV, outBits 8 or 10, outSub 1 = 4:2:0, 0 = 4:4:4
API void gurt_yuv(void *c, const uint8_t *in, uint8_t *out, int w, int h, int inBytes, int inSub, int outBits, int outSub, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig, unsigned seed) {
  Ctx &x = *(Ctx *)c; Scene s = scene(w, h, lut, n, mask, masks, ras, rw, rh, detail, vig); const int cw = inSub ? (w + 1) / 2 : w, ch = inSub ? (h + 1) / 2 : h; const size_t Y = (size_t)w * h, C = (size_t)cw * ch; const float sc = inBytes == 1 ? 1 / 255.f : 1 / 65535.f, mid = inBytes == 1 ? 128 / 255.f : 32768 / 65535.f;
  auto get = [&](size_t i) { return inBytes == 1 ? in[i] * sc : ((const uint16_t *)in)[i] * sc; };
  const int ow = outSub ? (w + 1) / 2 : w, oh = outSub ? (h + 1) / 2 : h; const size_t OC = (size_t)ow * oh; const float q = float(1 << (outBits - 8)); const int top = (1 << outBits) - 1; const bool wide = outBits > 8;
  auto put = [&](size_t i, float v, float d) { int k = std::max(0, std::min(top, (int)std::floor(v * q + .5f + d * .5f))); if (wide) ((uint16_t *)out)[i] = (uint16_t)k; else out[i] = (uint8_t)k; };
  x.chroma.resize(Y * 2); float *cb = x.chroma.data(); auto par = [&](int k, const std::function<void(int, int)> &f) { x.pool.par(k, f); };
  render(s, x.work, false, par, [&](int y, float *r) {
    // chroma sits level with every other column and halfway between two rows
    int j0 = y, j1 = y; float fy = 0; if (inSub) { float v = (y + .5f) / 2 - .5f; int j = (int)std::floor(v); fy = v - j; j0 = std::max(0, j); j1 = std::min(ch - 1, j + 1); }
    for (int i = 0; i < w; i++) { float u, v; if (inSub) { int a = i / 2, b = i & 1 ? std::min(cw - 1, a + 1) : a; auto C2 = [&](size_t base) { return ((get(base + (size_t)j0 * cw + a) + get(base + (size_t)j0 * cw + b)) * (1 - fy) + (get(base + (size_t)j1 * cw + a) + get(base + (size_t)j1 * cw + b)) * fy) / 2; }; u = C2(Y); v = C2(Y + C); } else { u = get(Y + (size_t)y * w + i); v = get(Y + C + (size_t)y * w + i); }
      const float l = get((size_t)y * w + i); u -= mid; v -= mid; r[i * 3] = l + 1.5748f * v; r[i * 3 + 1] = l - .187324f * u - .468124f * v; r[i * 3 + 2] = l + 1.8556f * u; }
  }, [&](int y, const float *r) {
    for (int i = 0; i < w; i++) { const float *p = r + i * 3, l = lum(p), a = (p[2] - l) / 1.8556f, b = (p[0] - l) / 1.5748f; put((size_t)y * w + i, 16 + 219 * l, noise(i, y, seed)); if (outSub) { cb[((size_t)y * w + i) * 2] = a; cb[((size_t)y * w + i) * 2 + 1] = b; } else { put(Y + (size_t)y * w + i, 128 + 224 * a, noise(i, y, seed + 7)); put(Y + OC + (size_t)y * w + i, 128 + 224 * b, noise(i, y, seed + 13)); } }
  });
  if (outSub) par(oh, [&](int a, int b) { for (int j = a; j < b; j++) { const int y0 = j * 2, y1 = std::min(h - 1, y0 + 1); for (int i = 0; i < ow; i++) { const int xs[3] = {std::max(0, i * 2 - 1), std::min(w - 1, i * 2), std::min(w - 1, i * 2 + 1)}; for (int k = 0; k < 2; k++) { float v = 0; for (int yy : {y0, y1}) { const float *p = cb + (size_t)yy * w * 2 + k; v += p[xs[0] * 2] + 2 * p[xs[1] * 2] + p[xs[2] * 2]; } put(Y + OC * k + (size_t)j * ow + i, 128 + 224 * v / 8, noise(i, j, seed + 7 + 6 * k)); } } } });
}
