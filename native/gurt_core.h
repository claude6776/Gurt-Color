// Gurt Color spatial renderer: masks, per-mask grades, midtone detail and vignette on top of 3D LUTs.
// One implementation for exports (render.cpp) and the Resolve effect. engine/gurt_engine/spatial.py holds the readable
// reference version and app/src/gl.ts the preview version; tests compare all three.
//
// Works on eight pixels at a time. With -mavx2 that is one instruction, otherwise two of four.
// Coordinates: "height units". X = u * aspect, Y = v, origin top left, so circles stay round.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <functional>
#include <vector>
#include <immintrin.h>
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wpsabi"

namespace gurt {
constexpr int MASK_N = 20, DETAIL_N = 7, VIG_N = 10, MAX_MASKS = 24;
enum Kind { SHAPE = 0, RASTER = 1, SKY = 2, ROAD = 3 };
// A mask is 20 floats: 0 kind, 1 cx, 2 cy (height units), 3 scale, 4 rotation, 5 rx, 6 ry, 7 power, 8 feather, 9 opacity, 10 invert,
// 11 raster index, 12 ref x, 13 ref y, 14 threshold, 15 chroma scale, 16 detail, 17..19 unused
struct Scene {
  int w = 0, h = 0, n = 33, masks = 0, rw = 0, rh = 0;
  const float *lut = nullptr;     // (masks + 1) cubes of n^3 * 4 floats (rgb + padding), global grade first, red fastest
  const float *mask = nullptr;    // masks * MASK_N
  const float *raster = nullptr;  // rasters * rh * rw
  float detail[DETAIL_N] = {};    // detail, texture, sharpen, protect highlights, protect shadows, noise, on
  float vig[VIG_N] = {};          // amount, cx, cy, rx, ry, power, feather, protect highlights, protect shadows, on
};
#define GI inline __attribute__((always_inline))

// ---- eight at a time ----
typedef float V __attribute__((vector_size(32)));
typedef int32_t I __attribute__((vector_size(32)));
typedef uint32_t U __attribute__((vector_size(32)));
typedef uint16_t U16 __attribute__((vector_size(16)));
typedef uint8_t U8 __attribute__((vector_size(8)));
template <class T> GI T ld(const void *p) { T v; memcpy(&v, p, sizeof v); return v; }
template <class T> GI void st(void *p, const T &v) { memcpy(p, &v, sizeof v); }
GI V v1(float x) { return V{x, x, x, x, x, x, x, x}; }
GI V ramp(int x) { return v1((float)x) + V{0, 1, 2, 3, 4, 5, 6, 7}; }
#ifdef __AVX2__
GI V vmin(V a, V b) { return (V)_mm256_min_ps((__m256)a, (__m256)b); }
GI V vmax(V a, V b) { return (V)_mm256_max_ps((__m256)a, (__m256)b); }
GI V vsqrt(V a) { return (V)_mm256_sqrt_ps((__m256)a); }
GI V vfloor(V a) { return (V)_mm256_floor_ps((__m256)a); }
GI I toInt(V a) { return (I)_mm256_cvttps_epi32((__m256)a); }
GI V toFloat(I a) { return (V)_mm256_cvtepi32_ps((__m256i)a); }
GI bool any(I m) { return _mm256_movemask_ps((__m256)m); }
#else
struct Half { __m128 a, b; };
GI Half cut(V v) { Half h; memcpy(&h, &v, 32); return h; }
GI V glue(__m128 a, __m128 b) { Half h{a, b}; V v; memcpy(&v, &h, 32); return v; }
GI V vmin(V a, V b) { Half x = cut(a), y = cut(b); return glue(_mm_min_ps(x.a, y.a), _mm_min_ps(x.b, y.b)); }
GI V vmax(V a, V b) { Half x = cut(a), y = cut(b); return glue(_mm_max_ps(x.a, y.a), _mm_max_ps(x.b, y.b)); }
GI V vsqrt(V a) { Half x = cut(a); return glue(_mm_sqrt_ps(x.a), _mm_sqrt_ps(x.b)); }
GI V vfloor(V a) { Half x = cut(a); return glue(_mm_floor_ps(x.a), _mm_floor_ps(x.b)); }
GI I toInt(V a) { Half x = cut(a); __m128i r[2] = {_mm_cvttps_epi32(x.a), _mm_cvttps_epi32(x.b)}; return ld<I>(r); }
GI V toFloat(I a) { return __builtin_convertvector(a, V); }
GI bool any(I m) { Half x = cut((V)m); return _mm_movemask_ps(_mm_or_ps(x.a, x.b)); }
#endif
GI V vcl(V x, float a = 0, float b = 1) { return vmin(vmax(x, v1(a)), v1(b)); } // NaN becomes a
GI V vsm(float a, float b, V x) { V t = vcl((x - a) * (1 / (b - a))); return t * t * (3 - 2 * t); }
GI V vlum(V r, V g, V b) { return .2126f * r + .7152f * g + .0722f * b; }
GI V vabs(V a) { return (V)((I)a & 0x7fffffff); }
GI V pick(I m, V a, V b) { return (V)(((I)a & m) | ((I)b & ~m)); }
GI V vlog2(V x) { // x > 0, about 1e-7 relative
  I i = (I)x, e = (i - 0x3f3504f3) >> 23; V m = (V)(i - (e << 23)) - 1, s = m / (2 + m), z = s * s;
  return toFloat(e) + s * (2.885390081777927f + z * (.961796693925976f + z * (.577078016355585f + z * (.412198583111132f + z * .320598897975325f))));
}
GI V vexp2(V x) {
  x = vcl(x, -126, 126); V f = vfloor(x + .5f), r = x - f;
  V p = 1 + r * (.693147180559945f + r * (.240226506959101f + r * (.0555041086648216f + r * (.00961812910762848f + r * (.00133335581464284f + r * .000154035303933816f)))));
  return (V)((I)p + (toInt(f) << 23));
}
GI V vpow(V a, float e) { return vexp2(vlog2(vmax(a, v1(1e-30f))) * e); }
GI V vpower(V x, V y, float n) { // superellipse radius: n = 2 is an ellipse, higher is boxier
  if (n == 2) return vsqrt(x * x + y * y);
  x = vabs(x); y = vabs(y); V M = vmax(vmax(x, y), v1(1e-9f)); return M * vpow(1 + vpow(vmin(x, y) / M, n), 1 / n);
}

inline float cl(float x, float a = 0, float b = 1) { return x > a ? (x < b ? x : b) : a; } // NaN becomes a
inline float lum(const float *c) { return .2126f * c[0] + .7152f * c[1] + .0722f * c[2]; }
using Par = std::function<void(int, const std::function<void(int, int)> &)>; // run f(from, to) over 0..count, in parallel

// ---- LUTs ----
/** Where eight colors sit in the grid. Worked out once and reused for the global LUT and every mask's. */
struct Spots { int32_t at[8], s[8], t[8]; float w[4][8]; };
/** Tetrahedral, the same rule FFmpeg's lut3d uses. */
GI void place(Spots &o, int n, V r, V g, V b) {
  const int m = n - 1, R = 4, G = 4 * n, B = 4 * n * n; r = vcl(r) * (float)m; g = vcl(g) * (float)m; b = vcl(b) * (float)m;
  const V top = v1(m - 1.f), i = vmin(vfloor(r), top), j = vmin(vfloor(g), top), k = vmin(vfloor(b), top); r -= i; g -= j; b -= k;
  st(o.at, (toInt(k) * n + toInt(j)) * G + toInt(i) * 4);
  const V hi = vmax(r, g), lo = vmin(r, g), x = vmax(hi, b), z = vmin(lo, b), y = vmax(lo, vmin(hi, b));
  // step first along the largest part, last along the smallest
  const I rg = r > g, gb = g > b, rb = r > b, first = (rg & rb & R) | (~rg & gb & G) | (((rg & ~rb) | (~rg & ~gb)) & B), last = (rg & gb & B) | (rg & ~gb & G) | (~rg & rb & B) | (~rg & ~rb & R);
  st(o.s, first); st(o.t, R + G + B - last);
  st(o.w[0], 1 - x); st(o.w[1], x - y); st(o.w[2], y - z); st(o.w[3], z);
}
GI __m128 fetch(const float *lut, const Spots &o, int i, int corner) {
  const float *p = lut + o.at[i]; const __m128 a = _mm_mul_ps(_mm_loadu_ps(p), _mm_set1_ps(o.w[0][i])), b = _mm_mul_ps(_mm_loadu_ps(p + o.s[i]), _mm_set1_ps(o.w[1][i])), c = _mm_mul_ps(_mm_loadu_ps(p + o.t[i]), _mm_set1_ps(o.w[2][i])), d = _mm_mul_ps(_mm_loadu_ps(p + corner), _mm_set1_ps(o.w[3][i]));
  return _mm_add_ps(_mm_add_ps(a, b), _mm_add_ps(c, d));
}
GI __m128 trilin(const float *lut, int n, float r, float g, float b) { // only for comparing with the reference
  const int m = n - 1; float x = cl(r) * m, y = cl(g) * m, z = cl(b) * m; int i = std::min((int)x, m - 1), j = std::min((int)y, m - 1), k = std::min((int)z, m - 1);
  const __m128 u = _mm_set1_ps(x - i), v = _mm_set1_ps(y - j), w = _mm_set1_ps(z - k); const float *p = lut + ((size_t)(k * n + j) * n + i) * 4, *q = p + (size_t)4 * n * n;
  auto mix = [](__m128 a, __m128 b, __m128 t) { return _mm_add_ps(a, _mm_mul_ps(_mm_sub_ps(b, a), t)); }; auto L = [](const float *a) { return _mm_loadu_ps(a); }; const int s = 4 * n;
  return mix(mix(mix(L(p), L(p + 4), u), mix(L(p + s), L(p + s + 4), u), v), mix(mix(L(q), L(q + 4), u), mix(L(q + s), L(q + s + 4), u), v), w);
}
GI void columns(const __m128 *q, V &r, V &g, V &b) { // eight rgb_ rows to three columns
  __m128 o[6]; for (int h = 0; h < 2; h++) { const __m128 *a = q + h * 4, x = _mm_unpacklo_ps(a[0], a[1]), y = _mm_unpacklo_ps(a[2], a[3]), z = _mm_unpackhi_ps(a[0], a[1]), w = _mm_unpackhi_ps(a[2], a[3]); o[h] = _mm_movelh_ps(x, y); o[2 + h] = _mm_movehl_ps(y, x); o[4 + h] = _mm_movelh_ps(z, w); }
  r = ld<V>(o); g = ld<V>(o + 2); b = ld<V>(o + 4);
}

// ---- masks ----
inline float raster(const float *a, int w, int h, float u, float v) {
  float x = cl(u * w - .5f, 0, w - 1.f), y = cl(v * h - .5f, 0, h - 1.f); int i = std::min((int)x, w - 2), j = std::min((int)y, h - 2); float f = x - i, g = y - j; const float *p = a + (size_t)j * w + i;
  return (p[0] * (1 - f) + p[1] * f) * (1 - g) + (p[w] * (1 - f) + p[w + 1] * f) * g;
}
struct Prep { float co, si, inv, A; };
inline Prep prep(const float *m, float A) { return {std::cos(m[4]), std::sin(m[4]), 1 / std::max(m[3], 1e-4f), A}; }
/** Weight of one mask at eight pixels. X, Y in height units, r g b is the ungraded picture. */
GI V weight(const Scene &s, const float *m, const Prep &p, V X, float Y, V r, V g, V b) {
  V w; const int kind = (int)m[0]; const V dx = X - m[1]; const float dy = Y - m[2];
  if (kind <= RASTER) {
    const V qx = (dx * p.co + dy * p.si) * p.inv, qy = (dy * p.co - dx * p.si) * p.inv;
    if (kind == SHAPE) w = 1 - vsm(1 - m[8], 1 + m[8], vpower(qx * (1 / m[5]), qy * (1 / m[6]), m[7]));
    else { const V u = (qx + m[12]) * (1 / p.A), v = qy + m[13]; for (int i = 0; i < 8; i++) w[i] = raster(s.raster + (size_t)m[11] * s.rw * s.rh, s.rw, s.rh, u[i], v[i]); }
  } else {
    const V h = dy * p.co - dx * p.si, M = vmax(r, vmax(g, b)); const float e = m[8] * .3f + .01f, c = m[15];
    if (kind == SKY) w = (1 - vsm(-e, e, h)) * vsm(m[14] - .07f, m[14] + .05f, M) * (1 - vsm(.10f * c, .30f * c, r - b));
    else w = vsm(-e, e, h) * (1 - vsm(.06f * c, .16f * c, M - vmin(r, vmin(g, b)))) * vsm(.10f, .20f, M) * (1 - vsm(m[14], m[14] + .1f, M));
  }
  if (m[10] > .5f) w = 1 - w;
  return w * m[9];
}
inline float weight(const Scene &s, const float *m, const Prep &p, float X, float Y, const float *c) { return weight(s, m, p, v1(X), Y, v1(c[0]), v1(c[1]), v1(c[2]))[0]; }

// ---- edge-aware split of brightness into base and detail (fast guided filter) ----
struct Guided {
  int w = 0, h = 0, f = 1; std::vector<float> a, b, g; float part[72];
  static void box(std::vector<float> &v, int w, int h, int r, std::vector<float> &t, const Par &par) {
    t.resize(v.size());
    par(h, [&](int y0, int y1) { for (int y = y0; y < y1; y++) { const float *s = &v[(size_t)y * w]; float *d = &t[(size_t)y * w]; double sum = 0; int n = 0; for (int x = 0; x < std::min(r, w); x++) sum += s[x], n++;
      int x = 0; for (; x < w && (x <= r || x + r >= w); x++) { if (x + r < w) sum += s[x + r], n++; if (x - r - 1 >= 0) sum -= s[x - r - 1], n--; d[x] = float(sum / n); }
      const double k = 1. / (2 * r + 1); for (; x + r < w; x++) { sum += (double)s[x + r] - s[x - r - 1]; d[x] = float(sum * k); }
      n = 2 * r + 1; for (; x < w; x++) { sum -= s[x - r - 1]; n--; d[x] = float(sum / n); } } });
    par((w + 31) / 32, [&](int c0, int c1) { const int x0 = c0 * 32, m = std::min(w, c1 * 32) - x0; std::vector<double> buf(m, 0.); double *sum = buf.data(); int n = 0; for (int y = 0; y < std::min(r, h); y++, n++) { const float *q = &t[(size_t)y * w + x0]; for (int x = 0; x < m; x++) sum[x] += q[x]; }
      for (int y = 0; y < h; y++) { if (y + r < h) { n++; const float *q = &t[(size_t)(y + r) * w + x0]; for (int x = 0; x < m; x++) sum[x] += q[x]; } if (y - r - 1 >= 0) { n--; const float *q = &t[(size_t)(y - r - 1) * w + x0]; for (int x = 0; x < m; x++) sum[x] -= q[x]; }
        const double k = 1. / n; float *d = &v[(size_t)y * w + x0]; for (int x = 0; x < m; x++) d[x] = float(sum[x] * k); } });
  }
  /** Y: brightness 0..65535, stride apart. */
  void build(const uint16_t *Y, size_t stride, int W, int H, int across, int r, float eps, float noise, const Par &par) {
    f = std::min(64, std::max(1, (int)std::lround((double)W / across))); w = (W + f - 1) / f; h = (H + f - 1) / f; std::vector<float> m((size_t)w * h), v((size_t)w * h), t;
    par(h, [&](int y0, int y1) { std::vector<uint32_t> col(W); for (int y = y0; y < y1; y++) { std::fill(col.begin(), col.end(), 0u); const int Y1 = std::min(H, (y + 1) * f); for (int j = y * f; j < Y1; j++) { const uint16_t *q = Y + stride * j; uint32_t *c = col.data(); for (int x = 0; x < W; x++) c[x] += q[x]; }
      for (int x = 0; x < w; x++) { const int X1 = std::min(W, (x + 1) * f); uint64_t s = 0; for (int i = x * f; i < X1; i++) s += col[i]; const float q = float(s / (65535. * (X1 - x * f) * (Y1 - y * f))); m[(size_t)y * w + x] = q; v[(size_t)y * w + x] = q * q; } } });
    box(m, w, h, r, t, par); box(v, w, h, r, t, par); a.resize(m.size()); b.resize(m.size()); g.resize(m.size()); const float ng = (.006f + .02f * noise) * (.006f + .02f * noise);
    par(h, [&](int y0, int y1) { for (size_t i = (size_t)y0 * w; i < (size_t)y1 * w; i++) { float q = std::max(0.f, v[i] - m[i] * m[i]); a[i] = q / (q + eps); b[i] = m[i] * (1 - a[i]); g[i] = q / (q + ng); } });
    box(a, w, h, r, t, par); box(b, w, h, r, t, par); box(g, w, h, r, t, par);
    for (int k = 0; k < 72; k++) part[k] = (f / 2 + k + .5f) / f - .5f;
  }
  /** One full-width row, blended between the small picture's pixels. out needs f + 16 spare. */
  void row(const std::vector<float> &z, int y, int W, float *line, float *out) const {
    const float v = cl((y + .5f) / f - .5f, 0, h - 1.f); const int j = std::min((int)v, std::max(0, h - 2)), j2 = std::min(j + 1, h - 1); const float q = v - j, *p0 = &z[(size_t)j * w], *p1 = &z[(size_t)j2 * w];
    for (int i = 0; i < w; i++) line[i] = p0[i] * (1 - q) + p1[i] * q;
    for (int x = 0; x < f / 2; x++) out[x] = line[0];
    for (int i = 0; i + 1 < w; i++) { const V c = v1(line[i]), d = v1(line[i + 1] - line[i]); float *o = out + f * i + f / 2; for (int k = 0; k < f; k += 8) st(o + k, c + d * ld<V>(part + k)); }
    for (int x = f * (w - 1) + f / 2; x < W; x++) out[x] = line[w - 1];
  }
};
struct Work { std::vector<uint16_t> px; std::vector<float> k; Guided d, t; }; // reused between frames
GI U16 pack16(V v) { return __builtin_convertvector(toInt(vcl(v) * 65535.f + .5f), U16); }
GI V open16(const uint16_t *p) { return toFloat(__builtin_convertvector(ld<U16>(p), I)); }

// in(y, r, g, b): fills one row, three planes. out(y, r, g, b): takes a finished one. Both may use up to 8 floats past the end.
template <class In, class Out> void render(const Scene &s, Work &wk, bool tri, const Par &par, In in, Out out) {
  const int W = s.w, H = s.h; const size_t S = (size_t)(W + 7) / 8 * 8, P = S + 80; const float A = (float)W / H, px = 1.f / H; Prep pr[MAX_MASKS]; const size_t cube = (size_t)s.n * s.n * s.n * 4; const int corner = 4 * (1 + s.n + s.n * s.n);
  float local = 0; for (int i = 0; i < s.masks; i++) { pr[i] = prep(s.mask + i * MASK_N, A); local += std::fabs(s.mask[i * MASK_N + 16]); }
  const bool det = s.detail[6] > .5f, vig = s.vig[9] > .5f && s.vig[0] != 0, own = det && local > 0;
  if (det) { wk.px.resize(S * H * 4); if (own) wk.k.resize(S * H); } // 16-bit r, g, b and brightness: half the memory of floats, which is what limits speed
  auto finish = [&](float *R, float *G, float *B, int y) { // vignette, then hand over
    if (vig) { const float *v = s.vig, Y = ((y + .5f) * px - v[2]) / v[4], ix = 1 / v[3]; for (int x = 0; x < W; x += 8) { const V d = vpower(((ramp(x) + .5f) * px - v[1]) * ix, v1(Y), v[5]); if (!any(d > 1 - v[6])) continue;
      V r = ld<V>(R + x), g = ld<V>(G + x), b = ld<V>(B + x); const V l = vlum(r, g, b), q = 1 - v[0] * vsm(1 - v[6], 1 + v[6], d) * (1 - v[7] * vsm(.55f, 1.f, l)) * (1 - v[8] * (1 - vsm(0.f, .25f, l))); st(R + x, vcl(r * q)); st(G + x, vcl(g * q)); st(B + x, vcl(b * q)); } }
    out(y, R, G, B);
  };
  par(H, [&](int y0, int y1) {
    std::vector<float> buf(P * 6); float *r = buf.data(), *g = r + P, *b = g + P, *R = b + P, *G = R + P, *B = G + P; Spots at; __m128 q[8]; V w[MAX_MASKS];
    for (int y = y0; y < y1; y++) {
      in(y, r, g, b); const float Y = (y + .5f) * px; uint16_t *o = det ? &wk.px[S * 4 * y] : nullptr; float *K = own ? &wk.k[S * y] : nullptr;
      for (int x = 0; x < W; x += 8) {
        const V c0 = ld<V>(r + x), c1 = ld<V>(g + x), c2 = ld<V>(b + x), X = (ramp(x) + .5f) * px; int use[MAX_MASKS], n = 0; V k = v1(0);
        for (int i = 0; i < s.masks; i++) { const V z = weight(s, s.mask + i * MASK_N, pr[i], X, Y, c0, c1, c2); if (!any(z >= 1e-4f)) continue; use[n] = i; w[n++] = z; k += z * s.mask[i * MASK_N + 16]; }
        if (tri) for (int i = 0; i < 8; i++) { const __m128 a = trilin(s.lut, s.n, c0[i], c1[i], c2[i]); q[i] = a; for (int j = 0; j < n; j++) q[i] = _mm_add_ps(q[i], _mm_mul_ps(_mm_sub_ps(trilin(s.lut + cube * (use[j] + 1), s.n, c0[i], c1[i], c2[i]), a), _mm_set1_ps(w[j][i]))); }
        else { place(at, s.n, c0, c1, c2); for (int i = 0; i < 8; i++) q[i] = fetch(s.lut, at, i, corner);
          if (n) { __m128 a[8]; memcpy(a, q, sizeof a); for (int j = 0; j < n; j++) { const float *lut = s.lut + cube * (use[j] + 1); float z[8]; st(z, w[j]); for (int i = 0; i < 8; i++) q[i] = _mm_add_ps(q[i], _mm_mul_ps(_mm_sub_ps(fetch(lut, at, i, corner), a[i]), _mm_set1_ps(z[i]))); } } }
        V a, d, e; columns(q, a, d, e); a = vcl(a); d = vcl(d); e = vcl(e);
        if (det) { st(o + x, pack16(a)); st(o + S + x, pack16(d)); st(o + S * 2 + x, pack16(e)); st(o + S * 3 + x, pack16(vlum(a, d, e))); if (own) st(K + x, k); } else { st(R + x, a); st(G + x, d); st(B + x, e); }
      }
      if (!det) finish(R, G, B, y);
    }
  });
  if (!det) return;
  const float *D = s.detail; const bool tex = D[1] != 0, mid = D[0] != 0 || own, sharp = D[2] != 0; const uint16_t *bright = &wk.px[S * 3];
  if (mid) wk.d.build(bright, S * 4, W, H, 480, 10, .0036f, D[5], par);
  if (tex) wk.t.build(bright, S * 4, W, H, 1440, 4, .0025f, D[5], par);
  const float core = .0015f + .015f * D[5], c2 = core * core, un = 1 / 65535.f; const int step = std::max(1, (int)std::lround(W / 1920.));
  par(H, [&](int y0, int y1) {
    std::vector<float> buf(P * 11); float *R = buf.data(), *G = R + P, *B = G + P, *line = B + P, *d[3], *t[3], *side = line + P * 7; for (int i = 0; i < 3; i++) { d[i] = line + P * (1 + i); t[i] = line + P * (4 + i); }
    for (int y = y0; y < y1; y++) {
      const uint16_t *o = &wk.px[S * 4 * y], *L = o + S * 3, *up = bright + S * 4 * std::max(0, y - step), *dn = bright + S * 4 * std::min(H - 1, y + step);
      if (mid) { wk.d.row(wk.d.a, y, W, line, d[0]); wk.d.row(wk.d.b, y, W, line, d[1]); wk.d.row(wk.d.g, y, W, line, d[2]); }
      if (tex) { wk.t.row(wk.t.a, y, W, line, t[0]); wk.t.row(wk.t.b, y, W, line, t[1]); wk.t.row(wk.t.g, y, W, line, t[2]); }
      if (sharp) for (int x = 0; x < W; x++) side[x] = (L[std::max(0, x - step)] + L[std::min(W - 1, x + step)]) * un;
      auto soft = [&](V z) { const V a = z * z; return a * z / (a + c2); };
      for (int x = 0; x < W; x += 8) {
        const V l = open16(L + x) * un, keep = vsm(0, .02f + .30f * D[4], l) * (1 - vsm(.98f - .38f * D[3], 1, l)); V add = v1(0);
        if (mid) { V k = v1(D[0]); if (own) k += ld<V>(&wk.k[S * y + x]); add += k * ld<V>(d[2] + x) * soft(l - (ld<V>(d[0] + x) * l + ld<V>(d[1] + x))); }
        if (tex) add += D[1] * ld<V>(t[2] + x) * soft(l - (ld<V>(t[0] + x) * l + ld<V>(t[1] + x)));
        if (sharp) add += D[2] * soft(l - (ld<V>(side + x) + (open16(up + x) + open16(dn + x)) * un) * .25f);
        const V q = pick(l > 1e-4f, vcl((l + add * keep) / vmax(l, v1(1e-4f)), .25f, 4), v1(1)) * un;
        st(R + x, vcl(open16(o + x) * q)); st(G + x, vcl(open16(o + S + x) * q)); st(B + x, vcl(open16(o + S * 2 + x) * q));
      }
      finish(R, G, B, y);
    }
  });
}
} // namespace gurt
#pragma GCC diagnostic pop
