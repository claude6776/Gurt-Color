// Gurt Color spatial renderer: masks, per-mask grades, midtone detail and vignette on top of 3D LUTs.
// One implementation for exports (render.cpp) and the Resolve effect. engine/gurt_engine/spatial.py holds the readable
// reference version and app/src/gl.ts the preview version; tests compare all three.
//
// Coordinates: "height units". X = u * aspect, Y = v, origin top left, so circles stay round.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <functional>
#include <vector>
#include <xmmintrin.h>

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
inline float cl(float x, float a = 0, float b = 1) { return x > a ? (x < b ? x : b) : a; } // NaN becomes a
inline float sm(float a, float b, float x) { float t = cl((x - a) / (b - a)); return t * t * (3 - 2 * t); }
inline float lum(const float *c) { return .2126f * c[0] + .7152f * c[1] + .0722f * c[2]; }

// tetrahedral lookup, the same rule FFmpeg's lut3d uses. trilinear matches the preview's graphics card sampling.
inline __m128 tetra(const float *lut, int n, const float *c) {
  const int m = n - 1; float x = cl(c[0]) * m, y = cl(c[1]) * m, z = cl(c[2]) * m;
  int i = std::min((int)x, m - 1), j = std::min((int)y, m - 1), k = std::min((int)z, m - 1);
  const float r = x - i, g = y - j, b = z - k; const float *p = lut + ((size_t)(k * n + j) * n + i) * 4;
  const ptrdiff_t R = 4, G = 4 * n, B = (ptrdiff_t)4 * n * n; ptrdiff_t s, t; float w0, w1, w2, w3;
  if (r > g) { if (g > b) { s = R; t = R + G; w0 = 1 - r; w1 = r - g; w2 = g - b; w3 = b; } else if (r > b) { s = R; t = R + B; w0 = 1 - r; w1 = r - b; w2 = b - g; w3 = g; } else { s = B; t = R + B; w0 = 1 - b; w1 = b - r; w2 = r - g; w3 = g; } }
  else { if (b > g) { s = B; t = G + B; w0 = 1 - b; w1 = b - g; w2 = g - r; w3 = r; } else if (b > r) { s = G; t = G + B; w0 = 1 - g; w1 = g - b; w2 = b - r; w3 = r; } else { s = G; t = R + G; w0 = 1 - g; w1 = g - r; w2 = r - b; w3 = b; } }
  __m128 o = _mm_mul_ps(_mm_loadu_ps(p), _mm_set1_ps(w0)); o = _mm_add_ps(o, _mm_mul_ps(_mm_loadu_ps(p + s), _mm_set1_ps(w1)));
  o = _mm_add_ps(o, _mm_mul_ps(_mm_loadu_ps(p + t), _mm_set1_ps(w2))); return _mm_add_ps(o, _mm_mul_ps(_mm_loadu_ps(p + R + G + B), _mm_set1_ps(w3)));
}
inline __m128 trilin(const float *lut, int n, const float *c) {
  const int m = n - 1; float x = cl(c[0]) * m, y = cl(c[1]) * m, z = cl(c[2]) * m;
  int i = std::min((int)x, m - 1), j = std::min((int)y, m - 1), k = std::min((int)z, m - 1);
  const __m128 u = _mm_set1_ps(x - i), v = _mm_set1_ps(y - j), w = _mm_set1_ps(z - k); const float *p = lut + ((size_t)(k * n + j) * n + i) * 4, *q = p + (size_t)4 * n * n;
  auto mix = [](__m128 a, __m128 b, __m128 t) { return _mm_add_ps(a, _mm_mul_ps(_mm_sub_ps(b, a), t)); }; auto L = [](const float *a) { return _mm_loadu_ps(a); }; const int s = 4 * n;
  return mix(mix(mix(L(p), L(p + 4), u), mix(L(p + s), L(p + s + 4), u), v), mix(mix(L(q), L(q + 4), u), mix(L(q + s), L(q + s + 4), u), v), w);
}
inline float power(float x, float y, float n) { // superellipse radius: n = 2 is an ellipse, higher is boxier
  x = std::fabs(x); y = std::fabs(y); if (n == 2) return std::sqrt(x * x + y * y);
  float M = std::max(x, y); if (M < 1e-9f) return 0; float q = std::min(x, y) / M; return M * std::pow(1 + std::pow(q, n), 1 / n);
}
inline float raster(const float *a, int w, int h, float u, float v) {
  float x = cl(u * w - .5f, 0, w - 1.f), y = cl(v * h - .5f, 0, h - 1.f); int i = std::min((int)x, w - 2), j = std::min((int)y, h - 2); float f = x - i, g = y - j; const float *p = a + (size_t)j * w + i;
  return (p[0] * (1 - f) + p[1] * f) * (1 - g) + (p[w] * (1 - f) + p[w + 1] * f) * g;
}
struct Prep { float co, si, inv, A; };
// weight of one mask at a pixel. X, Y in height units, src is the ungraded pixel
inline float weight(const Scene &s, const float *m, const Prep &p, float X, float Y, const float *src) {
  float w; const int kind = (int)m[0];
  if (kind <= RASTER) {
    float dx = X - m[1], dy = Y - m[2], qx = (dx * p.co + dy * p.si) * p.inv, qy = (-dx * p.si + dy * p.co) * p.inv;
    if (kind == SHAPE) { float d = power(qx / m[5], qy / m[6], m[7]); w = d <= 1 - m[8] ? 1 : d >= 1 + m[8] ? 0 : 1 - sm(1 - m[8], 1 + m[8], d); }
    else w = raster(s.raster + (size_t)m[11] * s.rw * s.rh, s.rw, s.rh, (qx + m[12]) / p.A, qy + m[13]);
  } else {
    float h = (Y - m[2]) * p.co - (X - m[1]) * p.si, M = std::max({src[0], src[1], src[2]}), N = std::min({src[0], src[1], src[2]}), e = m[8] * .3f + .01f;
    if (kind == SKY) w = h >= e ? 0 : (1 - sm(-e, e, h)) * sm(m[14] - .07f, m[14] + .05f, M) * (1 - sm(.10f * m[15], .30f * m[15], src[0] - src[2]));
    else w = h <= -e ? 0 : sm(-e, e, h) * (1 - sm(.06f * m[15], .16f * m[15], M - N)) * sm(.10f, .20f, M) * (1 - sm(m[14], m[14] + .1f, M));
  }
  if (m[10] > .5f) w = 1 - w;
  return w * m[9];
}
using Par = std::function<void(int, const std::function<void(int, int)> &)>; // run f(from, to) over 0..count, in parallel

// edge-aware split of brightness into base and detail (fast guided filter)
struct Guided {
  int w = 0, h = 0, f = 1; std::vector<float> a, b, g;
  static void box(std::vector<float> &v, int w, int h, int r, std::vector<float> &t, const Par &par) {
    t.resize(v.size());
    par(h, [&](int y0, int y1) { for (int y = y0; y < y1; y++) { const float *s = &v[(size_t)y * w]; float *d = &t[(size_t)y * w]; double sum = 0; int n = 0; for (int x = 0; x < std::min(r, w); x++) sum += s[x], n++;
      for (int x = 0; x < w; x++) { if (x + r < w) sum += s[x + r], n++; if (x - r - 1 >= 0) sum -= s[x - r - 1], n--; d[x] = float(sum / n); } } });
    par(w, [&](int x0, int x1) { std::vector<double> sum(x1 - x0, 0.); int n = 0; for (int y = 0; y < std::min(r, h); y++, n++) for (int x = x0; x < x1; x++) sum[x - x0] += t[(size_t)y * w + x];
      for (int y = 0; y < h; y++) { if (y + r < h) { n++; const float *q = &t[(size_t)(y + r) * w]; for (int x = x0; x < x1; x++) sum[x - x0] += q[x]; } if (y - r - 1 >= 0) { n--; const float *q = &t[(size_t)(y - r - 1) * w]; for (int x = x0; x < x1; x++) sum[x - x0] -= q[x]; }
        float *d = &v[(size_t)y * w]; for (int x = x0; x < x1; x++) d[x] = float(sum[x - x0] / n); } });
  }
  void build(const std::vector<float> &Y, int W, int H, int across, int r, float eps, float noise, const Par &par) {
    f = std::max(1, (int)std::lround((double)W / across)); w = (W + f - 1) / f; h = (H + f - 1) / f; std::vector<float> m((size_t)w * h), v((size_t)w * h), t;
    par(h, [&](int y0, int y1) { for (int y = y0; y < y1; y++) for (int x = 0; x < w; x++) { double s = 0; int n = 0; const int X1 = std::min(W, (x + 1) * f), Y1 = std::min(H, (y + 1) * f); for (int j = y * f; j < Y1; j++) for (int i = x * f; i < X1; i++) s += Y[(size_t)j * W + i], n++; float q = float(s / n); m[(size_t)y * w + x] = q; v[(size_t)y * w + x] = q * q; } });
    box(m, w, h, r, t, par); box(v, w, h, r, t, par); a.resize(m.size()); b.resize(m.size()); g.resize(m.size()); const float ng = (.006f + .02f * noise) * (.006f + .02f * noise);
    for (size_t i = 0; i < m.size(); i++) { float q = std::max(0.f, v[i] - m[i] * m[i]); a[i] = q / (q + eps); b[i] = m[i] * (1 - a[i]); g[i] = q / (q + ng); }
    box(a, w, h, r, t, par); box(b, w, h, r, t, par); box(g, w, h, r, t, par);
  }
  void at(int x, int y, float &A, float &B, float &G) const {
    float u = cl((x + .5f) / f - .5f, 0, w - 1.f), v = cl((y + .5f) / f - .5f, 0, h - 1.f); int i = std::min((int)u, std::max(0, w - 2)), j = std::min((int)v, std::max(0, h - 2)); float p = u - i, q = v - j; size_t k = (size_t)j * w + i; const size_t dx = w > 1, dy = h > 1 ? w : 0;
    const float c0 = (1 - p) * (1 - q), c1 = p * (1 - q), c2 = (1 - p) * q, c3 = p * q; auto L = [&](const std::vector<float> &z) { return z[k] * c0 + z[k + dx] * c1 + z[k + dy] * c2 + z[k + dx + dy] * c3; }; A = L(a); B = L(b); G = L(g);
  }
};
struct Work { std::vector<float> rgb, y, k; Guided d, t; }; // reused between frames

// in: fills a row of w RGB floats. out: takes a finished row
template <class In, class Out> void render(const Scene &s, Work &wk, bool tri, const Par &par, In in, Out out) {
  const int W = s.w, H = s.h; const float A = (float)W / H, px = 1.f / H; Prep pr[MAX_MASKS]; const size_t cube = (size_t)s.n * s.n * s.n * 4;
  for (int i = 0; i < s.masks; i++) { const float *m = s.mask + i * MASK_N; pr[i] = {std::cos(m[4]), std::sin(m[4]), 1 / std::max(m[3], 1e-4f), A}; }
  bool det = s.detail[6] > .5f, vig = s.vig[9] > .5f && s.vig[0] != 0; const size_t N = (size_t)W * H;
  if (det) { wk.rgb.resize(N * 3); wk.y.resize(N); wk.k.resize(N); }
  auto finish = [&](float *row, int y) { // vignette, then hand over
    if (vig) { const float *v = s.vig, Y = (y + .5f) * px; for (int x = 0; x < W; x++) { float *c = row + x * 3, d = power(((x + .5f) * px - v[1]) / v[3], (Y - v[2]) / v[4], v[5]); if (d <= 1 - v[6]) continue;
      float l = lum(c), k = sm(1 - v[6], 1 + v[6], d) * (1 - v[7] * sm(.55f, 1.f, l)) * (1 - v[8] * (1 - sm(0.f, .25f, l))), q = 1 - v[0] * k; for (int i = 0; i < 3; i++) c[i] = cl(c[i] * q); } }
    out(y, row);
  };
  par(H, [&](int y0, int y1) {
    std::vector<float> src(W * 3), dst(det ? 0 : W * 3); float t4[4];
    for (int y = y0; y < y1; y++) {
      in(y, src.data()); float *o = det ? &wk.rgb[(size_t)y * W * 3] : dst.data(); const float Y = (y + .5f) * px;
      for (int x = 0; x < W; x++) {
        const float *c = &src[x * 3], X = (x + .5f) * px; auto look = [&](int i) { return tri ? trilin(s.lut + cube * i, s.n, c) : tetra(s.lut + cube * i, s.n, c); };
        const __m128 g = look(0); __m128 a = g; float k = 0;
        for (int i = 0; i < s.masks; i++) { const float *m = s.mask + i * MASK_N, w = weight(s, m, pr[i], X, Y, c); if (w < 1e-4f) continue; a = _mm_add_ps(a, _mm_mul_ps(_mm_sub_ps(look(i + 1), g), _mm_set1_ps(w))); k += w * m[16]; }
        _mm_storeu_ps(t4, a); for (int i = 0; i < 3; i++) o[x * 3 + i] = cl(t4[i]);
        if (det) { wk.y[(size_t)y * W + x] = lum(o + x * 3); wk.k[(size_t)y * W + x] = k; }
      }
      if (!det) finish(o, y);
    }
  });
  if (!det) return;
  const float *D = s.detail; const bool tex = D[1] != 0; wk.d.build(wk.y, W, H, 480, 10, .0036f, D[5], par); if (tex) wk.t.build(wk.y, W, H, 1440, 4, .0025f, D[5], par);
  const float core = .0015f + .015f * D[5], c2 = core * core; const int st = std::max(1, (int)std::lround(W / 1920.));
  par(H, [&](int y0, int y1) {
    std::vector<float> row(W * 3);
    for (int y = y0; y < y1; y++) {
      const float *c = &wk.rgb[(size_t)y * W * 3]; const size_t r = (size_t)y * W; const size_t up = (size_t)std::max(0, y - st) * W, dn = (size_t)std::min(H - 1, y + st) * W;
      for (int x = 0; x < W; x++) {
        const float l = wk.y[r + x], keep = sm(0, .02f + .30f * D[4], l) * (1 - sm(.98f - .38f * D[3], 1, l)); float a, b, g, add = 0; auto soft = [&](float d) { return d * d * d / (d * d + c2); };
        const float k1 = D[0] + wk.k[r + x]; if (k1 != 0) { wk.d.at(x, y, a, b, g); add += k1 * g * soft(l - (a * l + b)); }
        if (tex) { wk.t.at(x, y, a, b, g); add += D[1] * g * soft(l - (a * l + b)); }
        if (D[2] != 0) { float n = (wk.y[r + std::max(0, x - st)] + wk.y[r + std::min(W - 1, x + st)] + wk.y[up + x] + wk.y[dn + x]) / 4; add += D[2] * soft(l - n); }
        const float q = l > 1e-4f ? cl((l + add * keep) / l, .25f, 4) : 1; for (int i = 0; i < 3; i++) row[x * 3 + i] = cl(c[x * 3 + i] * q);
      }
      finish(row.data(), y);
    }
  });
}
} // namespace gurt
