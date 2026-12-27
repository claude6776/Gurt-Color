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
  void par(int n, const std::function<void(int, int)> &fn) { f = &fn; count = n; step = (std::max(1, n / (int(t.size() + 1) * 4)) + 1) / 2 * 2; next = 0; { std::lock_guard<std::mutex> l(m); busy = (int)t.size(); gen++; } go.notify_all(); run(); std::unique_lock<std::mutex> l(m); done.wait(l, [&] { return !busy; }); }
};
struct Ctx { Pool pool; Work work; explicit Ctx(int n) : pool(n) {} };
Scene scene(int w, int h, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig) {
  Scene s; s.w = w; s.h = h; s.n = n; s.lut = lut; s.mask = mask; s.masks = std::min(masks, (int)MAX_MASKS); s.raster = ras; s.rw = rw; s.rh = rh; memcpy(s.detail, detail, sizeof s.detail); memcpy(s.vig, vig, sizeof s.vig); return s;
}
GI U mixh(U x) { x ^= x >> 16; x *= 0x7feb352dU; x ^= x >> 15; x *= 0x846ca68bU; return x ^ (x >> 16); }
// a different, repeatable dot pattern on every frame, so smooth skies don't turn into stripes
GI V noise(int x, int y, uint32_t seed) { const U h = mixh((U{0, 1, 2, 3, 4, 5, 6, 7} + (uint32_t)x) * 374761393u + ((uint32_t)y * 668265263u + seed)); return toFloat((I)(h & 0xffff) - (I)(h >> 16)) * (1 / 65536.f); }
}
API int gurt_version() { return 3; }
API void *gurt_new(int threads) { return new Ctx(std::max(1, std::min(threads, 64))); }
API void gurt_free(void *c) { delete (Ctx *)c; }
API void gurt_rgb(void *c, const float *in, float *out, int w, int h, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig, int tri) {
  Ctx &x = *(Ctx *)c; Scene s = scene(w, h, lut, n, mask, masks, ras, rw, rh, detail, vig);
  render(s, x.work, tri, [&](int k, const std::function<void(int, int)> &f) { x.pool.par(k, f); }, [&](int y, float *r, float *g, float *b) { const float *p = in + (size_t)y * w * 3; for (int i = 0; i < w; i++, p += 3) { r[i] = p[0]; g[i] = p[1]; b[i] = p[2]; } },
         [&](int y, const float *r, const float *g, const float *b) { float *p = out + (size_t)y * w * 3; for (int i = 0; i < w; i++, p += 3) { p[0] = r[i]; p[1] = g[i]; p[2] = b[i]; } });
}
// in: full-range Rec.709 planar YUV. inBytes 1 (8-bit) or 2 (16-bit), sub 1 = 4:2:0, 0 = 4:4:4
// out: video-range Rec.709 planar YUV, outBits 8 or 10, outSub 1 = 4:2:0, 0 = 4:4:4
API void gurt_yuv(void *c, const uint8_t *in, uint8_t *out, int w, int h, int inBytes, int inSub, int outBits, int outSub, const float *lut, int n, const float *mask, int masks, const float *ras, int rw, int rh, const float *detail, const float *vig, unsigned seed) {
  Ctx &x = *(Ctx *)c; Scene s = scene(w, h, lut, n, mask, masks, ras, rw, rh, detail, vig); const int cw = inSub ? (w + 1) / 2 : w, ch = inSub ? (h + 1) / 2 : h; const size_t Y = (size_t)w * h, C = (size_t)cw * ch; const float sc = inBytes == 1 ? 1 / 255.f : 1 / 65535.f, mid = inBytes == 1 ? 128 / 255.f : 32768 / 65535.f;
  const int ow = outSub ? (w + 1) / 2 : w, oh = outSub ? (h + 1) / 2 : h; const size_t OC = (size_t)ow * oh; const float q = float(1 << (outBits - 8)), top = float((1 << outBits) - 1); const bool wide = outBits > 8;
  // whole rows at a time; the last few go through a small buffer so nothing is touched past the end
  auto get = [&](size_t at, int count, float *o) { for (int i = 0; i < count; i += 8) { uint8_t t[16]; const uint8_t *p = in + (at + i) * inBytes; if (i + 8 > count) { memset(t, 0, 16); memcpy(t, p, (size_t)(count - i) * inBytes); p = t; } st(o + i, (inBytes == 1 ? toFloat(__builtin_convertvector(ld<U8>(p), I)) : open16((const uint16_t *)p)) * sc); } };
  auto put = [&](size_t at, int count, int y, uint32_t sd, auto &&value) { for (int i = 0; i < count; i += 8) { const I k = toInt(vcl(vfloor(value(i) * q + .5f + noise(i, y, sd) * .5f), 0, top)); uint8_t t[16]; if (wide) st(t, __builtin_convertvector(k, U16)); else st(t, __builtin_convertvector(k, U8)); memcpy(out + (at + i) * (wide ? 2 : 1), t, i + 8 > count ? (size_t)(count - i) * (wide ? 2 : 1) : wide ? 16 : 8); } };
  render(s, x.work, false, [&](int k, const std::function<void(int, int)> &f) { x.pool.par(k, f); }, [&](int y, float *R, float *G, float *B) {
    thread_local std::vector<float> tmp; tmp.resize((size_t)w * 4 + 128); float *u = tmp.data(), *v = u + w + 32, *t = v + w + 32;
    get((size_t)y * w, w, R); // brightness first, turned into red below
    if (!inSub) { get(Y + (size_t)y * w, w, u); get(Y + C + (size_t)y * w, w, v); }
    else { // chroma sits level with every other column and halfway between two rows
      const float at = (y + .5f) / 2 - .5f; const int j = (int)std::floor(at), j0 = std::max(0, j), j1 = std::min(ch - 1, j + 1); const float f = at - j; float *t2 = t + cw + 24;
      for (int c2 = 0; c2 < 2; c2++) { float *o = c2 ? v : u; const size_t base = Y + C * c2; get(base + (size_t)j0 * cw, cw, t); get(base + (size_t)j1 * cw, cw, t2); for (int i = 0; i < cw; i += 8) st(t + i, ld<V>(t + i) * (1 - f) + ld<V>(t2 + i) * f); t[cw] = t[cw - 1];
        for (int i = 0; i < cw; i += 8) { const V a = ld<V>(t + i), b = (a + ld<V>(t + i + 1)) * .5f; st(o + i * 2, __builtin_shuffle(a, b, I{0, 8, 1, 9, 2, 10, 3, 11})); st(o + i * 2 + 8, __builtin_shuffle(a, b, I{4, 12, 5, 13, 6, 14, 7, 15})); } }
    }
    for (int i = 0; i < w; i += 8) { const V l = ld<V>(R + i), a = ld<V>(u + i) - mid, b = ld<V>(v + i) - mid; st(R + i, l + 1.5748f * b); st(G + i, l - .187324f * a - .468124f * b); st(B + i, l + 1.8556f * a); }
  }, [&](int y, const float *R, const float *G, const float *B) {
    thread_local std::vector<float> tmp; tmp.resize((size_t)w * 3 + 128); float *l = tmp.data(), *half[2] = {l + w + 32, l + w + 32 + ow + 16}; // half: chroma for two rows added up
    for (int i = 0; i < w; i += 8) st(l + i, vlum(ld<V>(R + i), ld<V>(G + i), ld<V>(B + i)));
    put((size_t)y * w, w, y, seed, [&](int i) { return 16 + 219 * ld<V>(l + i); });
    for (int k = 0; k < 2; k++) { const float *c2 = k ? R : B, m = 224 / (k ? 1.5748f : 1.8556f); const size_t base = Y + OC * k; const uint32_t sd = seed + 7 + 6 * k;
      if (!outSub) { put(base + (size_t)y * w, w, y, sd, [&](int i) { return 128 + m * (ld<V>(c2 + i) - ld<V>(l + i)); }); continue; }
      thread_local std::vector<float> dif; dif.resize((size_t)w + 32); float *d = dif.data() + 8, *o = half[k]; const bool odd = y & 1; for (int i = 0; i < w; i += 8) st(d + i, ld<V>(c2 + i) - ld<V>(l + i)); d[-1] = d[0]; d[w] = d[w - 1];
      for (int i = 0; i < ow; i += 8) { const V a = ld<V>(d + i * 2 - 1), b = ld<V>(d + i * 2 + 7), e = ld<V>(d + i * 2), f = ld<V>(d + i * 2 + 8), g = ld<V>(d + i * 2 + 1), h2 = ld<V>(d + i * 2 + 9); const I ev{0, 2, 4, 6, 8, 10, 12, 14}; const V z = __builtin_shuffle(a, b, ev) + 2 * __builtin_shuffle(e, f, ev) + __builtin_shuffle(g, h2, ev); st(o + i, odd ? ld<V>(o + i) + z : z); }
      if (odd || y == h - 1) { const float e = m / (odd ? 8 : 4); put(base + (size_t)(y / 2) * ow, ow, y / 2, sd, [&](int i) { return 128 + e * ld<V>(o + i); }); } }
  });
}
