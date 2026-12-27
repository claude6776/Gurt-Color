// Gurt Color OpenFX plugin. The math mirrors engine/gurt_engine/color.py; tests/test_plugin.py compares them.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <list>
#include <memory>
#include <mutex>
#include <string>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#endif
#include "ofxImageEffect.h"
#include "ofxMessage.h"
#include "ofxMultiThread.h"
#include "gurt_core.h"

namespace {
const char *PID = "com.gurt.GurtColor";
OfxHost *gHost;
const OfxPropertySuiteV1 *gP;
const OfxImageEffectSuiteV1 *gE;
const OfxParameterSuiteV1 *gA;
const OfxMultiThreadSuiteV1 *gT;
const OfxMessageSuiteV1 *gM;

using V3 = std::array<float, 3>;
struct Look { const char *n; float lift[3], gamma[3], gain[3], con, sat; int nh; float hues[8][4], aff[10], lay[15]; };
const Look LOOKS[] = {
#include "looks.inc"
};
const int NL = sizeof LOOKS / sizeof *LOOKS, V2_LOOKS = 16; // Resolve projects store a look's place in the menu, so Custom must stay where version 2 had it
int lookAt(int menu) { return menu < V2_LOOKS ? std::max(menu, 0) : menu == V2_LOOKS ? NL : std::min(menu, NL) - 1; } // menu place to table place, where NL means Custom
int menuAt(int look) { return look == NL ? V2_LOOKS : look < V2_LOOKS ? look : look + 1; }

inline float cl(float x, float a = 0, float b = 1) { return x < a ? a : x > b ? b : x; } // NaN falls through; see px()
inline float mix(float a, float b, float t) { return a + (b - a) * t; }
inline float lum(const float *c) { return .2126f * c[0] + .7152f * c[1] + .0722f * c[2]; }
inline float px(float x) { return x > 0 ? (x < 1 ? x : 1) : 0; } // also turns NaN into 0

struct Cube { int n = 0; std::vector<float> d; };
using CubeP = std::shared_ptr<const Cube>;

// table order: red fastest, then green, then blue
inline void sample(const Cube &l, float r, float g, float b, float *o) {
  const int n = l.n, m = n - 1;
  const float x = px(r) * m, y = px(g) * m, z = px(b) * m;
  const int i = std::min((int)x, m - 1), j = std::min((int)y, m - 1), k = std::min((int)z, m - 1);
  const float u = x - i, v = y - j, w = z - k;
  const float *p = &l.d[((size_t)(k * n + j) * n + i) * 3], *q = p + (size_t)n * n * 3;
  const int s = n * 3;
  for (int c = 0; c < 3; c++) {
    float e = (p[c] * (1 - u) + p[c + 3] * u) * (1 - v) + (p[c + s] * (1 - u) + p[c + s + 3] * u) * v;
    float f = (q[c] * (1 - u) + q[c + 3] * u) * (1 - v) + (q[c + s] * (1 - u) + q[c + s + 3] * u) * v;
    o[c] = e * (1 - w) + f * w;
  }
}
// Fitted to how Insta360's Ace Pro 2 LUT behaves; an estimate, used only when no LUT is given (see color.py)
void estimate(const float *in, float *o) {
  const float a = .3696f, k = 7.3517f, m = .5583f, g = 1.0207f, q = -.0115f, w = 1.0448f;
  static const float M[3][3] = {{1.9956f, -.8028f, -.1928f}, {-.2044f, 1.3539f, -.1495f}, {-.2905f, -.8657f, 2.1562f}};
  float l[3]; const float base = 1 / (1 + std::exp(k * m));
  for (int i = 0; i < 3; i++) { float x = px(in[i]), y = a * x + (1 - a - q) * g * (1 / (1 + std::exp(-k * (x - m))) - base) + q * x * x; l[i] = std::pow(std::max(y, 0.f), w); }
  for (int i = 0; i < 3; i++) o[i] = px(std::pow(std::max(0.f, M[i][0] * l[0] + M[i][1] * l[1] + M[i][2] * l[2]), 1 / w));
}

struct Set { // everything the grade depends on
  int look = 0, normal = 0; // look == NL means the custom values below
  double tw[10] = {100, 0, 0, 0, 0, 0, 0, 0, 0, 0}, bal[5] = {0, 1, 1, 1, 0}, cus[11] = {0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1}; // cus: lift, gamma, gain, contrast, saturation
  bool operator==(const Set &o) const { return look == o.look && normal == o.normal && !memcmp(tw, o.tw, sizeof tw) && !memcmp(bal, o.bal, sizeof bal) && !memcmp(cus, o.cus, sizeof cus); }
};
void convert(bool normal, const Cube *conv, const float *in, float *o) {
  if (normal) { for (int i = 0; i < 3; i++) o[i] = px(in[i]); return; }
  if (conv) { sample(*conv, in[0], in[1], in[2], o); return; }
  estimate(in, o);
}
void hue(const float *c, float &h, float &d) {
  float M = std::max({c[0], c[1], c[2]}), m = std::min({c[0], c[1], c[2]}); d = M - m; h = 0;
  if (d < 1e-5f) { d = 0; return; }
  h = M == c[0] ? (c[1] - c[2]) / d : M == c[1] ? 2 + (c[2] - c[0]) / d : 4 + (c[0] - c[1]) / d;
  h = std::fmod(h * 60 + 360, 360.f);
}
inline float sh(float x) { return x <= .88f ? x : .88f + .12f * (1 - std::exp(-(x - .88f) / .12f)); }
struct Pr { float b0, bg[3], bm, tone[4], lift[3], gamma[3], gain[3], con, sat, h[8][4]; int nh; };
Pr params(const Set &s) {
  Look custom{}; if (s.look == NL) { custom.con = s.cus[9]; custom.sat = s.cus[10]; for (int i = 0; i < 3; i++) { custom.lift[i] = s.cus[i]; custom.gamma[i] = s.cus[3 + i]; custom.gain[i] = s.cus[6 + i]; } }
  const Look &k = s.look == NL ? custom : LOOKS[s.look]; Pr p{}; const float S = s.tw[0] / 100, w = s.tw[2] / 50 * .09, t = s.tw[3] / 50 * .06;
  p.b0 = s.bal[0]; p.bg[0] = s.bal[1] * (1 + w + t / 2); p.bg[1] = s.bal[2] * (1 - t); p.bg[2] = s.bal[3] * (1 - w + t / 2);
  p.bm = std::max(-.6, s.bal[4] + s.tw[1] / 50 * .45);
  for (int i = 0; i < 3; i++) { p.lift[i] = k.lift[i] * S; p.gamma[i] = k.gamma[i] * S; p.gain[i] = mix(1, k.gain[i], S); }
  for (int i = 0; i < 4; i++) p.tone[i] = s.tw[6 + i] / 50;
  p.con = std::max(.5, mix(1, k.con, S) + s.tw[4] / 50 * .35); p.sat = std::max(0., mix(1, k.sat, S) * (1 + s.tw[5] / 50 * .6)); p.nh = k.nh;
  for (int i = 0; i < k.nh; i++) { p.h[i][0] = k.hues[i][0]; p.h[i][1] = k.hues[i][1]; p.h[i][2] = k.hues[i][2] * S; p.h[i][3] = k.hues[i][3] * S; }
  return p;
}
void grade(const Pr &p, float *c) { // c: converted pixel in, graded out. Same steps as grade_pixels in color.py
  const float piv = .435f;
  auto con = [&](float x) { return x < piv ? piv * std::pow(x / piv, p.con) : 1 - (1 - piv) * std::pow((1 - x) / (1 - piv), p.con); };
  // color cast, then exposure and black level mostly on brightness so colors stay put
  const float level = std::cbrt(p.bg[0] * p.bg[1] * p.bg[2]);
  auto fix = [&](float v) { return sh(std::pow(std::max(0.f, v + p.b0 * (1 - v)) * level, 1 / (1 + p.bm))); };
  for (int i = 0; i < 3; i++) c[i] *= p.bg[i] / level;
  float y = std::max(lum(c), 1e-4f); const float k = fix(y) / y;
  for (int i = 0; i < 3; i++) c[i] = .4f * fix(c[i]) + .6f * std::min(c[i] * k, 1.2f);
  // highlights, shadows, whites, blacks
  const float h = p.tone[0], s = p.tone[1], w = p.tone[2], b = p.tone[3];
  if (h != 0 || s != 0 || w != 0 || b != 0) {
    y = std::max(lum(c), 1e-4f); const float u = 1 - y, d = .6f * s * y * u * u * u + .6f * h * u * y * y * y + .07f * w * y * y * y * y * y;
    for (int i = 0; i < 3; i++) { float n = 1 - std::min(c[i], 1.f); c[i] = std::max(0.f, c[i] * (1 + d / y) + .06f * b * n * n * n * n * n); }
  }
  // look wheels
  for (int i = 0; i < 3; i++) { float x = std::max(0.f, c[i] + p.lift[i] * (1 - c[i])) * p.gain[i]; c[i] = cl(std::pow(sh(x), 1 / (1 + p.gamma[i]))); }
  y = lum(c); const float add = con(cl(y)) - y;
  for (int i = 0; i < 3; i++) c[i] = cl(.5f * con(c[i]) + .5f * (c[i] + add));
  // hue shifts and saturation
  float q = p.sat, dh = 0, hh, ch; hue(c, hh, ch);
  for (int i = 0; i < p.nh; i++) {
    float e = std::fabs(std::fmod(hh - p.h[i][0] + 540, 360.f) - 180);
    if (e < p.h[i][1]) { float f = (.5f + .5f * std::cos((float)M_PI * e / p.h[i][1])) * cl(ch * 5); dh += p.h[i][2] * f; q *= 1 + p.h[i][3] * f; }
  }
  if (dh != 0) {
    float a = dh * (float)M_PI / 180, co = std::cos(a), si = std::sin(a) / std::sqrt(3.f), R = c[0], G = c[1], B = c[2], m = (R + G + B) / 3 * (1 - co);
    c[0] = cl(R * co + m + (B - G) * si); c[1] = cl(G * co + m + (R - B) * si); c[2] = cl(B * co + m + (G - R) * si);
  }
  y = lum(c); ch = std::max({c[0], c[1], c[2]}) - std::min({c[0], c[1], c[2]});
  if (q > 1) q = 1 + (q - 1) * (1 - .75f * std::min(ch / .7f, 1.f)); // vivid paint and lights get less extra color
  for (int i = 0; i < 3; i++) { float d = c[i] - y; if (d > 1e-6f) q = std::min(q, (1 - y) / d); else if (d < -1e-6f) q = std::min(q, y / -d); } // stop at the edge, so hue never shifts
  for (int i = 0; i < 3; i++) c[i] = px(y + (c[i] - y) * q);
}

// ---- conversion LUT file ----
#ifdef _WIN32
std::wstring wide(const std::string &s) { int n = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, nullptr, 0); std::wstring w(n > 0 ? n : 1, 0); if (n > 0) MultiByteToWideChar(CP_UTF8, 0, s.c_str(), -1, &w[0], n); return w; }
FILE *openText(const std::string &s) { return _wfopen(wide(s).c_str(), L"rb"); }
long long stamp(const std::string &s) { WIN32_FILE_ATTRIBUTE_DATA d; if (!GetFileAttributesExW(wide(s).c_str(), GetFileExInfoStandard, &d)) return -1; return ((long long)d.ftLastWriteTime.dwHighDateTime << 32 | d.ftLastWriteTime.dwLowDateTime) ^ d.nFileSizeLow; }
#else
#include <sys/stat.h>
FILE *openText(const std::string &s) { return fopen(s.c_str(), "rb"); }
long long stamp(const std::string &s) { struct stat t; return stat(s.c_str(), &t) ? -1 : (long long)t.st_mtime ^ t.st_size; }
#endif
std::string appFile(const char *name) { // %APPDATA%\Gurt Color\name, as UTF-8
#ifdef _WIN32
  const wchar_t *a = _wgetenv(L"APPDATA"); if (!a) return ""; int n = WideCharToMultiByte(CP_UTF8, 0, a, -1, nullptr, 0, nullptr, nullptr); if (n < 2) return "";
  std::string s(n, 0); WideCharToMultiByte(CP_UTF8, 0, a, -1, &s[0], n, nullptr, nullptr); s.pop_back(); return s + "\\Gurt Color\\" + name;
#else
  const char *a = getenv("GURT_DATA"); return a ? std::string(a) + "/" + name : "";
#endif
}
bool parseNum(const char *&s, double &out) { // plain decimal, optional exponent, always '.'
  while (*s == ' ' || *s == '\t') s++; bool neg = *s == '-'; if (*s == '-' || *s == '+') s++;
  double v = 0; int dig = 0, ex = 0; for (; *s >= '0' && *s <= '9'; s++, dig++) v = v * 10 + (*s - '0');
  if (*s == '.') for (s++; *s >= '0' && *s <= '9'; s++, dig++) { v = v * 10 + (*s - '0'); ex--; }
  if (!dig) return false;
  if (*s == 'e' || *s == 'E') { s++; bool n = *s == '-'; if (*s == '-' || *s == '+') s++; int x = 0; for (; *s >= '0' && *s <= '9'; s++) x = std::min(x * 10 + (*s - '0'), 999); ex += n ? -x : x; }
  out = (neg ? -v : v) * std::pow(10., ex); return true;
}
CubeP readCube(const std::string &path) {
  FILE *f = openText(path); if (!f) return nullptr;
  auto c = std::make_shared<Cube>(); char b[512]; bool bad = false;
  while (fgets(b, sizeof b, f)) {
    char *s = b; while (*s == ' ' || *s == '\t') s++;
    if (!strncmp(s, "LUT_3D_SIZE", 11)) { c->n = atoi(s + 11); if (c->n < 2 || c->n > 129) { bad = true; break; } c->d.reserve((size_t)c->n * c->n * c->n * 3); }
    else if (strchr("-+.0123456789", *s) && *s) { double v[3]; const char *q = s; if (parseNum(q, v[0]) && parseNum(q, v[1]) && parseNum(q, v[2])) { if (c->d.size() > 6500000) { bad = true; break; } for (double x : v) c->d.push_back(px(x)); } }
  }
  fclose(f);
  if (bad || c->n < 2 || c->d.size() != (size_t)c->n * c->n * c->n * 3) return nullptr;
  return c;
}
std::mutex gMx;
struct File { std::string p; long long t; CubeP c; };
std::list<File> gFiles;
CubeP conversion(std::string p) {
  while (!p.empty() && strchr("\" \r\n\t", p.back())) p.pop_back();
  size_t i = p.find_first_not_of("\" \t"); if (i == std::string::npos) return nullptr; p = p.substr(i);
  long long t = stamp(p);
  std::lock_guard<std::mutex> g(gMx);
  for (auto &f : gFiles) if (f.p == p) { if (t == -1) return f.c; if (f.t == t) return f.c; f.t = t; return f.c = readCube(p); }
  if (t == -1) return nullptr;
  gFiles.push_front({p, t, readCube(p)}); if (gFiles.size() > 4) gFiles.pop_back();
  return gFiles.front().c;
}
struct Baked { Set s; CubeP conv, out; };
std::list<Baked> gBaked;
CubeP bake(const Set &s, const CubeP &conv) {
  { std::lock_guard<std::mutex> g(gMx); for (auto it = gBaked.begin(); it != gBaked.end(); ++it) if (it->s == s && it->conv == conv) { gBaked.splice(gBaked.begin(), gBaked, it); return gBaked.front().out; } }
  auto c = std::make_shared<Cube>(); const int n = c->n = 33; c->d.resize(n * n * n * 3); const Pr p = params(s); float *o = c->d.data();
  for (int b = 0; b < n; b++) for (int g = 0; g < n; g++) for (int r = 0; r < n; r++, o += 3) { float in[3] = {r / 32.f, g / 32.f, b / 32.f}; convert(s.normal, conv.get(), in, o); grade(p, o); }
  std::lock_guard<std::mutex> g(gMx); gBaked.push_front({s, conv, c}); if (gBaked.size() > 96) gBaked.pop_back();
  return c;
}

// ---- masks sent from the app ----
struct Areas { // see engine/gurt_engine/resolve.py
  int n = 0, pics = 0, w = 0, h = 0, times = 0; float rate = 30, aspect = 1.7778f; std::vector<float> fixed, adj, move, shift, pic;
  void at(double t, int i, float *m) const { // the mask's numbers at t seconds into the original clip
    std::copy_n(&fixed[i * gurt::MASK_N], gurt::MASK_N, m); static const int to[6] = {1, 2, 3, 4, 9, 14}; int a; float f = place(t, a); const int b = std::min(a + 1, times - 1);
    for (int k = 0; k < 6; k++) m[to[k]] = mix(move[((size_t)a * n + i) * 6 + k], move[((size_t)b * n + i) * 6 + k], f);
  }
  float place(double t, int &a) const { const double x = std::min(std::max(t, 0.) * rate, times - 1.); a = (int)x; return float(x - a); }
};
using AreasP = std::shared_ptr<const Areas>;
AreasP readAreas(const std::string &name) {
  for (char c : name) if (!isxdigit((unsigned char)c)) return nullptr; // only names the app makes
  static std::list<std::pair<std::string, AreasP>> kept; static std::mutex mx; if (name.empty()) return nullptr;
  std::lock_guard<std::mutex> g(mx); for (auto &k : kept) if (k.first == name) return k.second;
#ifdef _WIN32
  FILE *f = openText(appFile("resolve\\") + name + ".gurtfx");
#else
  FILE *f = openText(appFile("resolve/") + name + ".gurtfx");
#endif
  if (!f) return nullptr;
  auto a = std::make_shared<Areas>(); char tag[8]; int q[5]; float r[2]; bool ok = fread(tag, 1, 8, f) == 8 && !memcmp(tag, "GURTFX3\n", 8) && fread(q, 4, 5, f) == 5 && fread(r, 4, 2, f) == 2;
  ok = ok && q[0] >= 0 && q[0] <= 8 && q[1] >= 0 && q[1] <= q[0] && q[2] >= 0 && q[2] <= 4096 && q[3] >= 0 && q[3] <= 4096 && (!q[1] || (q[2] > 1 && q[3] > 1)) && q[4] >= 1 && q[4] <= 2000000 && r[0] > 0 && r[1] > .1f && r[1] < 10;
  if (ok) {
    a->n = q[0]; a->pics = q[1]; a->w = q[2]; a->h = q[3]; a->times = q[4]; a->rate = r[0]; a->aspect = r[1]; a->fixed.resize(a->n * gurt::MASK_N); a->adj.resize(a->n * 10); auto get = [&](std::vector<float> &v, size_t n) { v.resize(n); return !n || fread(v.data(), 4, n, f) == n; };
    for (int i = 0; i < a->n && ok; i++) ok = fread(&a->fixed[i * gurt::MASK_N], 4, gurt::MASK_N, f) == (size_t)gurt::MASK_N && fread(&a->adj[i * 10], 4, 10, f) == 10;
    std::vector<unsigned char> b((size_t)a->pics * a->w * a->h); ok = ok && get(a->move, (size_t)a->times * a->n * 6) && get(a->shift, (size_t)a->times * 2) && fread(b.data(), 1, b.size(), f) == b.size();
    a->pic.resize(b.size()); for (size_t i = 0; i < b.size(); i++) a->pic[i] = b[i] / 255.f;
    for (int i = 0; i < a->n && ok; i++) { const float *m = &a->fixed[i * gurt::MASK_N]; ok = m[0] >= 0 && m[0] <= 3 && (m[0] != 1 || (m[11] >= 0 && m[11] < a->pics)); }
    for (float x : a->fixed) ok = ok && std::isfinite(x); for (float x : a->move) ok = ok && std::isfinite(x);
  }
  fclose(f); if (!ok) return nullptr; kept.push_front({name, a}); if (kept.size() > 40) kept.pop_back(); return a;
}

// ---- images ----
struct Img { OfxPropertySetHandle h = nullptr; char *p = nullptr; int row = 0; OfxRectI b{};
  float *at(int x, int y) const { return x < b.x1 || x >= b.x2 || y < b.y1 || y >= b.y2 ? nullptr : (float *)(p + (ptrdiff_t)(y - b.y1) * row) + (ptrdiff_t)(x - b.x1) * 4; }
  bool get(OfxImageEffectHandle e, const char *clip, OfxTime t) {
    OfxImageClipHandle c; if (gE->clipGetHandle(e, clip, &c, nullptr) != kOfxStatOK || gE->clipGetImage(c, t, nullptr, &h) != kOfxStatOK || !h) { h = nullptr; return false; }
    char *d = nullptr, *co = nullptr; void *q = nullptr; gP->propGetPointer(h, kOfxImagePropData, 0, &q); p = (char *)q; gP->propGetInt(h, kOfxImagePropRowBytes, 0, &row); gP->propGetIntN(h, kOfxImagePropBounds, 4, &b.x1);
    gP->propGetString(h, kOfxImageEffectPropPixelDepth, 0, &d); gP->propGetString(h, kOfxImageEffectPropComponents, 0, &co);
    return p && d && !strcmp(d, kOfxBitDepthFloat) && co && !strcmp(co, kOfxImageComponentRGBA);
  }
  ~Img() { if (h) gE->clipReleaseImage(h); }
};
using Samp = std::vector<V3>;
Samp take(const Img &m) {
  Samp o; long long w = m.b.x2 - m.b.x1, h = m.b.y2 - m.b.y1, n = w * h; if (n <= 0) return o;
  long long st = std::max(1LL, n / 12000); if (st > 1 && w % st == 0) st++; o.reserve(n / st + 1);
  for (long long i = 0; i < n; i += st) { float *p = m.at(m.b.x1 + int(i % w), m.b.y2 - 1 - int(i / w)); // OpenFX rows run bottom to top; read from the top like the app does
    o.push_back({px(p[0]), px(p[1]), px(p[2])}); }
  return o;
}
struct Inst { std::mutex m; Samp last; };
std::mutex gLastM; Samp gLast; // newest frame rendered by any instance, a last resort
Inst *inst(OfxImageEffectHandle e) { OfxPropertySetHandle p; void *v = nullptr; if (gE->getPropertySet(e, &p) == kOfxStatOK) gP->propGetPointer(p, kOfxPropInstanceData, 0, &v); return (Inst *)v; }

// ---- parameters ----
const char *TW[10] = {"strength", "exposure", "warmth", "tint", "contrast", "saturation", "highlights", "shadows", "whites", "blacks"}, *BA[5] = {"balBlack", "balRed", "balGreen", "balBlue", "balGamma"},
           *CU[11] = {"cLiftR", "cLiftG", "cLiftB", "cGammaR", "cGammaG", "cGammaB", "cGainR", "cGainG", "cGainB", "cCon", "cSat"};
const char *DE[6] = {"dDetail", "dTexture", "dSharpen", "dHigh", "dShadow", "dNoise"}, *VI[9] = {"vAmount", "vX", "vY", "vRadius", "vFeather", "vAspect", "vRound", "vHigh", "vShadow"},
           *SP[12] = {"sX", "sY", "sWidth", "sHeight", "sTurn", "sFeather", "sExposure", "sContrast", "sWarmth", "sSaturation", "sDetail", "sStrength"};
struct Local { double de[6] = {0, 0, 0, 40, 30, 30}, vi[9] = {0, 50, 50, 75, 60, 0, 0, 30, 0}, sp[12] = {50, 70, 30, 30, 0, 60, 0, 0, 0, 0, 0, 100}; int invert = 0, on = 1, show = 0; double start = 0, amount = 100; AreasP areas; bool lost = false; // lost: a mask file that isn't there
  bool spot() const { return sp[11] > 0 && (sp[6] || sp[7] || sp[8] || sp[9] || sp[10]); }
  bool any() const { return de[0] || de[1] || de[2] || vi[0] || spot() || (areas && on && amount > 0); } };
OfxParamHandle par(OfxImageEffectHandle e, const char *n) { OfxParamSetHandle s; OfxParamHandle h = nullptr; if (gE->getParamSet(e, &s) == kOfxStatOK) gA->paramGetHandle(s, n, &h, nullptr); return h; }
Set read(OfxImageEffectHandle e, OfxTime t, CubeP &conv) {
  Set s; auto I = [&](const char *n, int &v) { if (auto h = par(e, n)) gA->paramGetValueAtTime(h, t, &v); }; auto D = [&](const char *n, double &v) { if (auto h = par(e, n)) gA->paramGetValueAtTime(h, t, &v); };
  I("look", s.look); s.look = lookAt(s.look); I("footage", s.normal); for (int i = 0; i < 10; i++) D(TW[i], s.tw[i]); for (int i = 0; i < 5; i++) D(BA[i], s.bal[i]);
  for (int i = 0; i < 11; i++) D(CU[i], s.cus[i]); s.normal = s.normal == 1;
  if (!s.normal) if (auto h = par(e, "convLut")) { char *p = nullptr; gA->paramGetValueAtTime(h, t, &p); conv = conversion(p && *p ? p : appFile("conversion.cube")); }
  return s;
}
Local local(OfxImageEffectHandle e, OfxTime t) {
  Local s; auto I = [&](const char *n, int &v) { if (auto h = par(e, n)) gA->paramGetValueAtTime(h, t, &v); }; auto D = [&](const char *n, double &v) { if (auto h = par(e, n)) gA->paramGetValueAtTime(h, t, &v); };
  for (int i = 0; i < 6; i++) D(DE[i], s.de[i]); for (int i = 0; i < 9; i++) D(VI[i], s.vi[i]); for (int i = 0; i < 12; i++) D(SP[i], s.sp[i]); I("sInvert", s.invert); I("areaOn", s.on); I("areaShow", s.show); D("areaStart", s.start); D("areaAmount", s.amount);
  if (auto h = par(e, "areaFile")) { char *p = nullptr; gA->paramGetValueAtTime(h, t, &p); if (p && *p) { s.areas = readAreas(p); s.lost = !s.areas; } } return s;
}
struct Read { double bal[5]; int rank[32]; };
float pct(const std::vector<float> &a, float p) { return a[std::min(a.size() - 1, (size_t)(p * a.size()))]; }
inline float soft(float x, float dead) { return std::fabs(x) <= dead ? 0 : x - (x > 0 ? dead : -dead); }
Read analyse(const Samp &in, const Set &s, const Cube *conv) { // mirrors analysis.py for a single frame
  std::vector<V3> P(in.size()); std::vector<float> Y(in.size()), raw(in.size()); for (size_t i = 0; i < in.size(); i++) { convert(s.normal, conv, in[i].data(), P[i].data()); raw[i] = Y[i] = lum(P[i].data()); }
  std::sort(Y.begin(), Y.end()); const float lo = pct(Y, .01f), md = pct(Y, .5f), hi = pct(Y, .99f), rg = pct(Y, .95f) - pct(Y, .05f), N = P.size();
  float sky = 0, green = 0, dirt = 0, white = 0, road = 0, warm = 0, gold = 0, lit = 0, top = 0, pale = 0, pave = 0, open = 0, mid = 0, lean = 0, sandy = 0; std::vector<float> greys[3]; double p4[3] = {0, 0, 0};
  for (size_t j = 0; j < P.size(); j++) {
    const auto &c = P[j]; float y = raw[j], h, d, row = j / N; hue(c.data(), h, d); float q = d / std::max({c[0], c[1], c[2], .01f}); const bool up = row < .55f, down = row > .45f, col = q > .14f && y > .08f;
    if (up && h > 180 && h < 255 && q > .3f && y > .25f) sky++; if (col && h > 65 && h < 170) green++; if (col && h > 8 && h <= 48) { dirt++; if (y > .55f) gold++; } if (col && (h < 60 || h > 330)) warm++;
    if (q < .16f && y > .62f) white++; if (down && q < .13f && y > .14f && y < .6f) road++; if (y > .5f) lit++; if (up && y > .72f) top++; if (q < .2f) pale++; if (q < .25f && y > .12f && y < .62f) pave++; if (row < .2f && y > .6f) open++;
    if (y > .15f && y < .85f) { mid++; if (c[0] > c[2] * 1.04f && q < .5f) lean++; if (c[2] > c[0] * 1.02f) lean--; } if (h > 12 && h < 55 && q > .05f && y > .15f) sandy++;
    if (q < .22f && y > .12f && y < .92f) for (int i = 0; i < 3; i++) greys[i].push_back(c[i]);
    for (int i = 0; i < 3; i++) { double v = std::max(c[i], 1e-4f); p4[i] += v * v * v * v; }
  }
  for (float *v : {&sky, &green, &dirt, &white, &road, &warm, &gold, &lit, &top, &pale, &pave, &open}) *v /= N; top /= .55f; const bool outside = open / .2f > .17f || rg > .49f; lean /= std::max(1.f, mid); sandy /= N;
  const float trail = rg > .49f && lean > -.25f && sandy > .085f && open / .2f < .5f && pave > .42f ? lean + .3f : 0; // sunlit dirt leans warm, asphalt leans blue
  const bool street = trail == 0 && outside && lean < -.22f && pave > .3f;
  const bool nt = md < .16f && lo < .08f && lit < .12f; // tag order matches tools/gen_looks.py
  float t[10] = {nt ? 1.f : 0, !nt && gold > .12f ? gold * 3 : 0, !nt && white > .3f ? white * 1.6f : 0, green > .14f ? green * 2 : 0, !nt && sky > .08f ? sky * 2.6f : 0, nt ? 0 : std::max(dirt > .16f ? dirt * (street ? .6f : 1.6f) : 0, std::min(1.f, trail * 1.6f)), !nt && rg < .42f ? .7f : 0,
                 !nt && sky < .03f && green < .05f && top < .3f && !outside && (warm > .4f || pale > .45f) ? .8f : 0, !nt && md > .42f && rg > .4f ? .6f : 0, std::max(road > .16f ? road * 2.6f : 0, !nt && outside && (pave > .4f || street) ? pave * 1.3f : 0) * (trail != 0 ? .35f : 1)};
  Read r; std::vector<std::pair<float, int>> v;
  for (int k = 1; k < NL; k++) { float a = !strcmp(LOOKS[k].n, "Film print") ? .3f : 0; for (int i = 0; i < 10; i++) a += t[i] * LOOKS[k].aff[i]; v.push_back({a, k}); }
  std::stable_sort(v.begin(), v.end(), [](auto &a, auto &b) { return a.first > b.first; }); for (int i = 0; i < NL - 1; i++) r.rank[i] = v[i].second;
  const float lift = -cl(soft(lo - .035f, .012f) * .7f, -.012f, .11f); auto L = [&](float x) { return std::max(0.f, x + lift * (1 - x)); };
  const float g = 1 + cl(soft(.95f / std::max(.3f, L(hi)) - 1, .03f), -.1f, nt ? .12f : .3f), tg = nt ? .15f : t[2] > 0 ? .56f : .42f, m2 = cl(L(md) * g, .03f, .95f);
  r.bal[0] = lift; r.bal[4] = cl(soft(std::log(m2) / std::log(tg) - 1, .08f) * .62f, -.25f, .45f);
  float ga[3] = {1, 1, 1}, part = greys[0].size() / N, sure = cl(part / .25f);
  if (part > .04f) {
    float a[3], w[3], dot = 0; for (int i = 0; i < 3; i++) { auto &n = greys[i]; size_t h = n.size() / 2; std::nth_element(n.begin(), n.begin() + h, n.end()); a[i] = n[h]; if (n.size() % 2 == 0) a[i] = (a[i] + *std::max_element(n.begin(), n.begin() + h)) / 2; w[i] = std::pow(p4[i] / N, .25); }
    float ya = lum(a), yw = lum(w); for (int i = 0; i < 3; i++) { ga[i] = ya / std::max(a[i], 1e-3f); dot += std::log(ga[i]) * std::log(yw / std::max(w[i], 1e-3f)); }
    if (dot < 0) sure *= .4f;
    const float e = (t[1] > 0 || nt ? .2f : .65f) * (.35f + .65f * sure); for (float &x : ga) x = cl(std::pow(x, e), .88f, 1.12f);
    if (std::max({ga[0], ga[1], ga[2]}) - std::min({ga[0], ga[1], ga[2]}) < .015f) ga[0] = ga[1] = ga[2] = 1;
  }
  for (int i = 0; i < 3; i++) r.bal[1 + i] = cl(g * ga[i], .75f, 1.5f);
  return r;
}

// ---- actions ----
void S(OfxPropertySetHandle p, const char *k, const char *v, int i = 0) { gP->propSetString(p, k, i, v); }
void I(OfxPropertySetHandle p, const char *k, int v, int i = 0) { gP->propSetInt(p, k, i, v); }
OfxStatus describe(OfxImageEffectHandle e) {
  OfxPropertySetHandle p; gE->getPropertySet(e, &p);
  S(p, kOfxPropLabel, "Gurt Color"); S(p, kOfxPropShortLabel, "Gurt Color"); S(p, kOfxPropLongLabel, "Gurt Color"); S(p, kOfxImageEffectPluginPropGrouping, "Gurt Color");
  S(p, kOfxPropPluginDescription, "Color looks and auto balance for action camera footage.");
  S(p, kOfxImageEffectPropSupportedContexts, kOfxImageEffectContextFilter); S(p, kOfxImageEffectPropSupportedContexts, kOfxImageEffectContextGeneral, 1);
  S(p, kOfxImageEffectPropSupportedPixelDepths, kOfxBitDepthFloat);
  I(p, kOfxImageEffectPluginPropSingleInstance, 0); I(p, kOfxImageEffectPluginPropHostFrameThreading, 0); I(p, kOfxImageEffectPropSupportsMultiResolution, 0); I(p, kOfxImageEffectPropSupportsTiles, 0);
  I(p, kOfxImageEffectPropTemporalClipAccess, 0); I(p, kOfxImageEffectPropSupportsMultipleClipDepths, 0); I(p, kOfxImageEffectPropSupportsMultipleClipPARs, 0);
  S(p, kOfxImageEffectPluginRenderThreadSafety, kOfxImageEffectRenderFullySafe);
  return kOfxStatOK;
}
OfxPropertySetHandle def(OfxParamSetHandle ps, const char *type, const char *name, const char *label, const char *hint, const char *parent = nullptr) {
  OfxPropertySetHandle p = nullptr; gA->paramDefine(ps, type, name, &p); S(p, kOfxPropLabel, label); S(p, kOfxPropShortLabel, label); S(p, kOfxPropLongLabel, label); S(p, kOfxParamPropScriptName, name); S(p, kOfxParamPropHint, hint); if (parent) S(p, kOfxParamPropParent, parent); return p;
}
void dbl(OfxParamSetHandle ps, const char *n, const char *l, const char *h, double lo, double hi, double d, double inc, int dig, const char *parent = nullptr) {
  auto p = def(ps, kOfxParamTypeDouble, n, l, h, parent); gP->propSetDouble(p, kOfxParamPropDefault, 0, d);
  for (auto k : {kOfxParamPropMin, kOfxParamPropDisplayMin}) gP->propSetDouble(p, k, 0, lo); for (auto k : {kOfxParamPropMax, kOfxParamPropDisplayMax}) gP->propSetDouble(p, k, 0, hi);
  gP->propSetDouble(p, kOfxParamPropIncrement, 0, inc); I(p, kOfxParamPropDigits, dig);
}
OfxStatus describeIn(OfxImageEffectHandle e) {
  OfxPropertySetHandle p; for (auto c : {kOfxImageEffectSimpleSourceClipName, kOfxImageEffectOutputClipName}) { gE->clipDefine(e, c, &p); S(p, kOfxImageEffectPropSupportedComponents, kOfxImageComponentRGBA); I(p, kOfxImageEffectPropSupportsTiles, 0); }
  OfxParamSetHandle ps; gE->getParamSet(e, &ps);
  def(ps, kOfxParamTypePushButton, "loadApp", "Load from Gurt Color", "Loads the grade you last sent with Send to Resolve in the Gurt Color app.");
  def(ps, kOfxParamTypePushButton, "autoBal", "Auto balance", "Reads the current frame and evens out exposure, black level and color cast.");
  def(ps, kOfxParamTypePushButton, "nextLook", "Next suggested look", "Reads the current frame and steps through looks, best match first.");
  p = def(ps, kOfxParamTypeChoice, "look", "Look", "The creative look."); for (int i = 0; i < NL; i++) S(p, kOfxParamPropChoiceOption, LOOKS[i].n, menuAt(i)); S(p, kOfxParamPropChoiceOption, "Custom (from Gurt Color)", V2_LOOKS); I(p, kOfxParamPropDefault, 0); I(p, kOfxParamPropAnimates, 0);
  dbl(ps, TW[0], "Strength", "How much of the look to apply.", 0, 150, 100, 1, 0);
  dbl(ps, TW[1], "Exposure", "Brighter or darker midtones.", -50, 50, 0, 1, 0); dbl(ps, TW[2], "Warmth", "Cooler to warmer.", -50, 50, 0, 1, 0); dbl(ps, TW[3], "Tint", "Green to magenta.", -50, 50, 0, 1, 0);
  dbl(ps, TW[4], "Contrast", "Softer to punchier.", -50, 50, 0, 1, 0); dbl(ps, TW[5], "Saturation", "Less to more color.", -50, 50, 0, 1, 0);
  dbl(ps, TW[6], "Highlights", "Bright areas, below the very brightest.", -50, 50, 0, 1, 0); dbl(ps, TW[7], "Shadows", "Dark areas, above the very darkest.", -50, 50, 0, 1, 0); dbl(ps, TW[8], "Whites", "The brightest end.", -50, 50, 0, 1, 0); dbl(ps, TW[9], "Blacks", "The darkest end.", -50, 50, 0, 1, 0);
  def(ps, kOfxParamTypePushButton, "resetAll", "Reset sliders", "Puts every slider back. The look, footage type and balance stay.");
  p = def(ps, kOfxParamTypeChoice, "footage", "Footage", "I-Log footage gets converted first. Normal color does not."); S(p, kOfxParamPropChoiceOption, "I-Log", 0); S(p, kOfxParamPropChoiceOption, "Normal color", 1); I(p, kOfxParamPropDefault, 0); I(p, kOfxParamPropAnimates, 0);
  p = def(ps, kOfxParamTypeString, "convLut", "Insta360 LUT file", "Path to Insta360's Ace Pro 2 I-Log to Rec.709 .cube file. Leave empty to use the one added in the Gurt Color app, or the built-in estimate if there is none."); S(p, kOfxParamPropStringMode, kOfxParamStringIsFilePath); I(p, kOfxParamPropStringFilePathExists, 1); S(p, kOfxParamPropDefault, ""); I(p, kOfxParamPropAnimates, 0);
  p = def(ps, kOfxParamTypeGroup, "balGroup", "Balance values", "Set by Auto balance. You can also change them by hand."); I(p, kOfxParamPropGroupOpen, 0);
  dbl(ps, BA[0], "Black level", "", -.3, .3, 0, .005, 3, "balGroup"); dbl(ps, BA[1], "Red gain", "", .3, 3, 1, .01, 3, "balGroup"); dbl(ps, BA[2], "Green gain", "", .3, 3, 1, .01, 3, "balGroup"); dbl(ps, BA[3], "Blue gain", "", .3, 3, 1, .01, 3, "balGroup"); dbl(ps, BA[4], "Midtones", "", -.5, 1, 0, .01, 3, "balGroup");
  def(ps, kOfxParamTypePushButton, "resetBal", "Reset balance", "Back to no balance correction.", "balGroup");
  p = def(ps, kOfxParamTypeGroup, "cusGroup", "Custom look values", "Used by the Custom look. Filled in by Load from Gurt Color."); I(p, kOfxParamPropGroupOpen, 0);
  const char *L[11] = {"Lift red", "Lift green", "Lift blue", "Gamma red", "Gamma green", "Gamma blue", "Gain red", "Gain green", "Gain blue", "Contrast", "Saturation"};
  for (int i = 0; i < 11; i++) dbl(ps, CU[i], L[i], "", i < 3 ? -.3 : i < 6 ? -.6 : i < 9 ? .3 : i == 9 ? .5 : 0, i < 3 ? .3 : i < 6 ? 1 : i < 9 ? 3 : 2, i < 6 ? 0 : 1, .01, 3, "cusGroup");
  // new in version 3, all off to begin with, so older projects look exactly as they did
  p = def(ps, kOfxParamTypeGroup, "detGroup", "Detail", "Texture without halos."); I(p, kOfxParamPropGroupOpen, 0);
  dbl(ps, DE[0], "Midtone detail", "Brings out shapes in gravel, bark and gear.", -50, 50, 0, 1, 0, "detGroup"); dbl(ps, DE[1], "Texture", "Fine surface detail.", 0, 50, 0, 1, 0, "detGroup"); dbl(ps, DE[2], "Sharpen", "The very finest edges.", 0, 50, 0, 1, 0, "detGroup");
  dbl(ps, DE[3], "Protect highlights", "", 0, 100, 40, 1, 0, "detGroup"); dbl(ps, DE[4], "Protect shadows", "", 0, 100, 30, 1, 0, "detGroup"); dbl(ps, DE[5], "Protect noise", "", 0, 100, 30, 1, 0, "detGroup");
  p = def(ps, kOfxParamTypeGroup, "vigGroup", "Vignette", "Darker or brighter edges."); I(p, kOfxParamPropGroupOpen, 0);
  dbl(ps, VI[0], "Vignette", "Darkens the edges, or brightens them below zero.", -100, 100, 0, 1, 0, "vigGroup"); dbl(ps, VI[1], "Center across", "", 0, 100, 50, 1, 0, "vigGroup"); dbl(ps, VI[2], "Center down", "", 0, 100, 50, 1, 0, "vigGroup"); dbl(ps, VI[3], "Size", "", 10, 150, 75, 1, 0, "vigGroup"); dbl(ps, VI[4], "Softness", "", 1, 100, 60, 1, 0, "vigGroup");
  dbl(ps, VI[5], "Shape", "", -100, 100, 0, 1, 0, "vigGroup"); dbl(ps, VI[6], "Squareness", "", 0, 100, 0, 1, 0, "vigGroup"); dbl(ps, VI[7], "Protect bright edges", "", 0, 100, 30, 1, 0, "vigGroup"); dbl(ps, VI[8], "Protect dark edges", "", 0, 100, 0, 1, 0, "vigGroup");
  p = def(ps, kOfxParamTypeGroup, "spotGroup", "Spot", "One soft oval you can place and keyframe here in Resolve."); I(p, kOfxParamPropGroupOpen, 0);
  dbl(ps, SP[0], "Across", "", -50, 150, 50, .5, 1, "spotGroup"); dbl(ps, SP[1], "Down", "", -50, 150, 70, .5, 1, "spotGroup"); dbl(ps, SP[2], "Width", "", 1, 200, 30, .5, 1, "spotGroup"); dbl(ps, SP[3], "Height", "", 1, 200, 30, .5, 1, "spotGroup"); dbl(ps, SP[4], "Turn", "", -180, 180, 0, 1, 1, "spotGroup"); dbl(ps, SP[5], "Edge softness", "", 0, 100, 60, 1, 0, "spotGroup");
  dbl(ps, SP[6], "Spot exposure", "", -50, 50, 0, 1, 0, "spotGroup"); dbl(ps, SP[7], "Spot contrast", "", -50, 50, 0, 1, 0, "spotGroup"); dbl(ps, SP[8], "Spot warmth", "", -50, 50, 0, 1, 0, "spotGroup"); dbl(ps, SP[9], "Spot saturation", "", -50, 50, 0, 1, 0, "spotGroup"); dbl(ps, SP[10], "Spot detail", "", -50, 50, 0, 1, 0, "spotGroup"); dbl(ps, SP[11], "Spot strength", "", 0, 100, 100, 1, 0, "spotGroup");
  auto box = [&](const char *n, const char *l, const char *h, int d, const char *g) { auto q = def(ps, kOfxParamTypeBoolean, n, l, h, g); I(q, kOfxParamPropDefault, d); }; box("sInvert", "Everything except the spot", "", 0, "spotGroup");
  p = def(ps, kOfxParamTypeGroup, "areaGroup", "Masks from Gurt Color", "Masks and tracking made in the app. Press Load from Gurt Color to fill this in."); I(p, kOfxParamPropGroupOpen, 0);
  box("areaOn", "Use the masks", "", 1, "areaGroup"); box("areaShow", "Show where they are", "Paints the masks red, to check they line up. Turn it off before you export.", 0, "areaGroup"); dbl(ps, "areaAmount", "Mask strength", "", 0, 100, 100, 1, 0, "areaGroup");
  dbl(ps, "areaStart", "Clip starts at, seconds", "If this timeline clip was trimmed, how many seconds into the original video it begins. Tracking lines up from here.", 0, 100000, 0, .04, 3, "areaGroup");
  p = def(ps, kOfxParamTypeString, "areaFile", "Mask file", "Which masks to use. Filled in by Load from Gurt Color.", "areaGroup"); S(p, kOfxParamPropStringMode, kOfxParamStringIsSingleLine); S(p, kOfxParamPropDefault, ""); I(p, kOfxParamPropAnimates, 0);
  return kOfxStatOK;
}
// Seconds from the start of the clip. Hosts count time in frames.
double seconds(OfxImageEffectHandle e, OfxTime t) {
  OfxImageClipHandle c; OfxPropertySetHandle p = nullptr; double fps = 0, first = 0; if (gE->clipGetHandle(e, kOfxImageEffectSimpleSourceClipName, &c, &p) == kOfxStatOK && p) { if (gP->propGetDouble(p, kOfxImageEffectPropFrameRate, 0, &fps) != kOfxStatOK) fps = 0; if (gP->propGetDouble(p, kOfxImageEffectPropFrameRange, 0, &first) != kOfxStatOK) first = 0; }
  if (fps < 1) { OfxPropertySetHandle q; if (gE->getPropertySet(e, &q) != kOfxStatOK || gP->propGetDouble(q, kOfxImageEffectPropFrameRate, 0, &fps) != kOfxStatOK || fps < 1) fps = 30; }
  if (!std::isfinite(first) || first > t || first < 0) first = 0; return (t - first) / fps;
}
struct Run { const std::function<void(int, int)> *f; int count; };
void slice(unsigned i, unsigned n, void *a) { auto &r = *(Run *)a; const int x = int((long long)r.count * i / n), y = int((long long)r.count * (i + 1) / n); if (y > x) (*r.f)(x, y); }
std::mutex gWorkM; std::list<std::unique_ptr<gurt::Work>> gWork;
/** Masks, detail and vignette, through the same renderer the app's exports use. */
void renderLocal(OfxImageEffectHandle e, OfxTime t, const Set &st, const CubeP &conv, const Local &L, const Img &s, const Img &d) {
  gurt::Scene z; z.w = s.b.x2 - s.b.x1; z.h = s.b.y2 - s.b.y1; const float A = (float)z.w / z.h; std::vector<float> table, luts; std::vector<CubeP> cubes{bake(st, conv)};
  auto add = [&](const float *m, const double *adj) { Set q = st; for (int i = 0; i < 9; i++) { q.tw[i + 1] += adj[i]; if (i > 4) q.tw[i + 1] = std::min(std::max(q.tw[i + 1], -50.), 50.); } cubes.push_back(bake(q, conv)); table.insert(table.end(), m, m + gurt::MASK_N); };
  double shift[2] = {0, 0}; float local = 0;
  if (L.areas && L.on && L.amount > 0) {
    const Areas &a = *L.areas; const double at = seconds(e, t) + L.start; int k; const float f = a.place(at, k); const int k2 = std::min(k + 1, a.times - 1); for (int c = 0; c < 2; c++) shift[c] = mix(a.shift[k * 2 + c], a.shift[k2 * 2 + c], f);
    for (int i = 0; i < a.n; i++) { float m[gurt::MASK_N]; double adj[10]; a.at(at, i, m); for (int c = 0; c < 10; c++) adj[c] = a.adj[i * 10 + c]; m[1] += (A - a.aspect) / 2; m[9] *= float(L.amount / 100); local += std::fabs(m[16]); add(m, adj); }
    if (a.pics) { z.raster = a.pic.data(); z.rw = a.w; z.rh = a.h; }
  }
  if (L.spot()) { const double *q = L.sp; float m[gurt::MASK_N] = {0, float(q[0] / 100 * A), float(q[1] / 100), 1, float(q[4] * M_PI / 180), float(q[2] / 200 * A), float(q[3] / 200), 2, float(std::max(.02, q[5] / 100)), float(q[11] / 100), float(L.invert)}; m[16] = float(q[10] / 50 * 1.6); local += std::fabs(m[16]);
    const double adj[10] = {q[6], q[8], 0, q[7], q[9], 0, 0, 0, 0, 0}; add(m, adj); }
  z.masks = (int)cubes.size() - 1; z.mask = table.data(); const size_t n = cubes[0]->d.size() / 3; luts.resize(n * 4 * cubes.size()); for (size_t c = 0; c < cubes.size(); c++) for (size_t i = 0; i < n; i++) for (int j = 0; j < 3; j++) luts[(c * n + i) * 4 + j] = cubes[c]->d[i * 3 + j]; z.lut = luts.data(); z.n = cubes[0]->n;
  const double *D = L.de, *V = L.vi; const float de[7] = {float(D[0] / 50 * 1.6), float(D[1] / 50 * 1.4), float(D[2] / 50 * 1.6), float(D[3] / 100), float(D[4] / 100), float(D[5] / 100), D[0] || D[1] || D[2] || local > 0 ? 1.f : 0.f}; std::copy_n(de, 7, z.detail);
  const double R = V[3] / 100, wide = A >= 1 ? std::pow(A, .5 + V[5] / 200) : std::pow(A, .5 - V[5] / 200); const float vg[10] = {float(V[0] / 100 * .85), float(V[1] / 100 * A + shift[0]), float(V[2] / 100 + shift[1]), float(R * wide), float(R * A / wide * .82), float(2 + V[6] / 100 * 6), float(std::max(.02, V[4] / 100)), float(V[7] / 100), float(V[8] / 100), V[0] ? 1.f : 0.f}; std::copy_n(vg, 10, z.vig);
  unsigned cpus = 1; if (gT) gT->multiThreadNumCPUs(&cpus); cpus = std::max(1u, std::min(cpus, 64u));
  gurt::Par par = [&](int count, const std::function<void(int, int)> &f) { Run r{&f, count}; unsigned k = std::min<unsigned>(cpus, count); if (k <= 1 || gT->multiThread(slice, k, &r) != kOfxStatOK) f(0, count); };
  std::unique_ptr<gurt::Work> wk; { std::lock_guard<std::mutex> g(gWorkM); if (!gWork.empty()) { wk = std::move(gWork.front()); gWork.pop_front(); } } if (!wk) wk = std::make_unique<gurt::Work>();
  auto in = [&](int y, float *r, float *g, float *b) { const float *p = s.at(s.b.x1, s.b.y2 - 1 - y); for (int x = 0; x < z.w; x++, p += 4) { r[x] = px(p[0]); g[x] = px(p[1]); b[x] = px(p[2]); } };
  const bool show = L.show && L.areas && L.on; const int own = L.areas ? L.areas->n : 0;
  auto out = [&](int y, const float *R3, const float *G3, const float *B3) { for (int x = 0; x < z.w; x++) { const int X = s.b.x1 + x, Y = s.b.y2 - 1 - y; float *o = d.at(X, Y); if (!o) continue; const float *p = s.at(X, Y); o[0] = R3[x]; o[1] = G3[x]; o[2] = B3[x]; o[3] = p[3];
    if (show) { float w = 0, q[3] = {px(p[0]), px(p[1]), px(p[2])}; for (int i = 0; i < own; i++) { const float *m = z.mask + i * gurt::MASK_N; gurt::Prep r{std::cos(m[4]), std::sin(m[4]), 1 / std::max(m[3], 1e-4f), A}; w = std::max(w, gurt::weight(z, m, r, (x + .5f) / z.h, (y + .5f) / z.h, q)); } const float l = lum(o); o[0] = mix(o[0], mix(l, 1, .62f), w * .72f); o[1] = mix(o[1], mix(l, .16f, .62f), w * .72f); o[2] = mix(o[2], mix(l, .28f, .62f), w * .72f); } } };
  gurt::render(z, *wk, false, par, in, out); std::lock_guard<std::mutex> g(gWorkM); if (gWork.size() < 4) gWork.push_back(std::move(wk));
}
struct Job { const Img *s, *d; OfxRectI w; const Cube *l; OfxImageEffectHandle e; };
void work(unsigned i, unsigned n, void *a) {
  const Job &j = *(Job *)a; const int h = j.w.y2 - j.w.y1, y0 = j.w.y1 + int((long long)h * i / n), y1 = j.w.y1 + int((long long)h * (i + 1) / n);
  for (int y = y0; y < y1; y++) {
    if (gE->abort(j.e)) return;
    for (int x = j.w.x1; x < j.w.x2; x++) { float *o = j.d->at(x, y); if (!o) continue; const float *s = j.s->at(x, y); if (!s) { o[0] = o[1] = o[2] = o[3] = 0; continue; } const float al = s[3]; sample(*j.l, s[0], s[1], s[2], o); o[3] = al; }
  }
}
OfxStatus render(OfxImageEffectHandle e, OfxPropertySetHandle in) {
  double t = 0; OfxRectI w{}; gP->propGetDouble(in, kOfxPropTime, 0, &t); gP->propGetIntN(in, kOfxImageEffectPropRenderWindow, 4, &w.x1);
  Img d, s; if (!d.get(e, kOfxImageEffectOutputClipName, t) || !s.get(e, kOfxImageEffectSimpleSourceClipName, t)) return gE->abort(e) ? kOfxStatOK : kOfxStatFailed;
  Samp sm = take(s); if (Inst *i = inst(e)) { std::lock_guard<std::mutex> g(i->m); i->last = sm; } { std::lock_guard<std::mutex> g(gLastM); gLast = std::move(sm); }
  CubeP conv; Set st = read(e, t, conv); const Local lo = local(e, t); if (lo.any()) { renderLocal(e, t, st, conv, lo, s, d); return kOfxStatOK; } // otherwise exactly what version 2 did
  CubeP l = bake(st, conv);
  Job j{&s, &d, w, l.get(), e}; unsigned n = 1; if (gT) gT->multiThreadNumCPUs(&n); n = std::max(1u, std::min(n, 64u));
  if (n == 1 || gT->multiThread(work, n, &j) != kOfxStatOK) work(0, 1, &j);
  return kOfxStatOK;
}
OfxStatus changed(OfxImageEffectHandle e, OfxPropertySetHandle in) {
  char *why = nullptr, *n = nullptr; gP->propGetString(in, kOfxPropChangeReason, 0, &why); gP->propGetString(in, kOfxPropName, 0, &n);
  if (!n || !why || strcmp(why, kOfxChangeUserEdited)) return kOfxStatReplyDefault;
  double t = 0; gP->propGetDouble(in, kOfxPropTime, 0, &t); OfxParamSetHandle ps; gE->getParamSet(e, &ps);
  auto put = [&](const double *b, const char *label) { gA->paramEditBegin(ps, label); for (int i = 0; i < 5; i++) if (auto h = par(e, BA[i])) gA->paramSetValue(h, b[i]); gA->paramEditEnd(ps); };
  auto tell = [&](const char *m) { if (gM) gM->message(e, kOfxMessageMessage, "gurtcolor", "%s", m); };
  if (!strcmp(n, "resetBal")) { const double z[5] = {0, 1, 1, 1, 0}; put(z, "Reset balance"); return kOfxStatOK; }
  if (!strcmp(n, "convLut")) { CubeP c; char *p = nullptr; if (auto h = par(e, n)) gA->paramGetValueAtTime(h, t, &p); if (p && *p && !conversion(p)) tell("Gurt Color couldn't read that LUT, so it's using its built-in I-Log estimate. Pick a 3D .cube file."); return kOfxStatOK; }
  if (!strcmp(n, "look")) { // layered looks bring detail and a vignette, and take them away again when you move on
    int m = 0; gA->paramGetValueAtTime(par(e, "look"), t, &m); const int k = lookAt(m); if (k == NL) return kOfxStatOK; const Local L = local(e, t); auto layered = [](const Look &q) { return q.lay[0] || q.lay[6]; };
    auto same = [&](const Look &q) { for (int i = 0; i < 15; i++) if (std::fabs(q.lay[i] - (i < 6 ? L.de[i] : L.vi[i - 6])) > .01) return false; return true; }; bool brought = false; for (auto &q : LOOKS) brought |= layered(q) && same(q);
    if (layered(LOOKS[k]) || brought) { gA->paramEditBegin(ps, "Look"); for (int i = 0; i < 15; i++) if (auto h = par(e, i < 6 ? DE[i] : VI[i - 6])) gA->paramSetValue(h, (double)LOOKS[k].lay[i]); gA->paramEditEnd(ps); } return kOfxStatOK;
  }
  if (!strcmp(n, "resetAll")) { gA->paramEditBegin(ps, "Reset sliders"); for (int i = 0; i < 10; i++) if (auto h = par(e, TW[i])) gA->paramSetValue(h, i ? 0. : 100.); gA->paramEditEnd(ps); return kOfxStatOK; }
  if (!strcmp(n, "loadApp")) {
    FILE *f = openText(appFile("resolve_grade.txt")); if (!f) { tell("Nothing to load yet. In the Gurt Color app, press Send to Resolve first."); return kOfxStatOK; }
    char b[256]; std::vector<std::pair<std::string, std::string>> kv; while (kv.size() < 96 && fgets(b, sizeof b, f)) { b[strcspn(b, "\r\n")] = 0; if (char *q = strchr(b, '=')) { *q = 0; kv.push_back({b, q + 1}); } } fclose(f);
    int look = -1; for (auto &x : kv) if (x.first == "look") { if (x.second == "Custom") look = NL; for (int i = 0; i < NL; i++) if (x.second == LOOKS[i].n) look = i; }
    if (look < 0) { tell("That grade is from a different version. Update Gurt Color and send it again."); return kOfxStatOK; }
    gA->paramEditBegin(ps, "Load from Gurt Color"); gA->paramSetValue(par(e, "look"), menuAt(look));
    for (auto &x : kv) {
      const char *k = x.first.c_str(), *v = x.second.c_str(); if (x.first == "footage") { gA->paramSetValue(par(e, k), atoi(v) == 1 ? 1 : 0); continue; }
      bool known = false; for (auto t : TW) known |= x.first == t; for (auto t : BA) known |= x.first == t; for (auto t : CU) known |= x.first == t; for (auto t : DE) known |= x.first == t; for (auto t : VI) known |= x.first == t; known |= x.first == "areaStart";
      if (x.first == "areaFile") { if (auto h = par(e, k)) gA->paramSetValue(h, v); if (*v && !readAreas(v)) tell("The masks for that grade are missing. In the Gurt Color app, press Send to Resolve again."); continue; }
      double d = 0; if (known && parseNum(v, d)) if (auto h = par(e, k)) gA->paramSetValue(h, d);
    }
    gA->paramEditEnd(ps); return kOfxStatOK;
  }
  const bool ab = !strcmp(n, "autoBal"); if (!ab && strcmp(n, "nextLook")) return kOfxStatReplyDefault;
  Samp sm; { Img s; if (s.get(e, kOfxImageEffectSimpleSourceClipName, t)) sm = take(s); }
  if (sm.empty()) if (Inst *i = inst(e)) { std::lock_guard<std::mutex> g(i->m); sm = i->last; }
  if (sm.empty()) { std::lock_guard<std::mutex> g(gLastM); sm = gLast; }
  if (sm.empty()) { tell("Gurt Color hasn't seen a frame yet. Move the playhead one frame and press the button again."); return kOfxStatOK; }
  CubeP conv; Set st = read(e, t, conv); Read r = analyse(sm, st, conv.get());
  if (ab) { put(r.bal, "Auto balance"); return kOfxStatOK; }
  int next = r.rank[0]; for (int i = 0; i < NL - 2; i++) if (r.rank[i] == st.look) next = r.rank[i + 1];
  if (auto h = par(e, "look")) { gA->paramEditBegin(ps, "Next suggested look"); gA->paramSetValue(h, menuAt(next)); gA->paramEditEnd(ps); }
  return kOfxStatOK;
}
template <class T> const T *suite(const char *n) { return (const T *)gHost->fetchSuite(gHost->host, n, 1); }
OfxStatus entry(const char *a, const void *h, OfxPropertySetHandle in, OfxPropertySetHandle) {
  try {
    OfxImageEffectHandle e = (OfxImageEffectHandle)h;
    if (!strcmp(a, kOfxActionLoad)) {
      if (!gHost) return kOfxStatErrMissingHostFeature; gP = suite<OfxPropertySuiteV1>(kOfxPropertySuite); gE = suite<OfxImageEffectSuiteV1>(kOfxImageEffectSuite); gA = suite<OfxParameterSuiteV1>(kOfxParameterSuite); gT = suite<OfxMultiThreadSuiteV1>(kOfxMultiThreadSuite); gM = suite<OfxMessageSuiteV1>(kOfxMessageSuite);
      return gP && gE && gA ? kOfxStatOK : kOfxStatErrMissingHostFeature;
    }
    if (!strcmp(a, kOfxActionUnload)) { std::lock_guard<std::mutex> g(gMx); gBaked.clear(); gFiles.clear(); return kOfxStatOK; }
    if (!strcmp(a, kOfxActionDescribe)) return describe(e);
    if (!strcmp(a, kOfxImageEffectActionDescribeInContext)) return describeIn(e);
    if (!strcmp(a, kOfxActionCreateInstance)) { OfxPropertySetHandle p; gE->getPropertySet(e, &p); gP->propSetPointer(p, kOfxPropInstanceData, 0, new Inst); return kOfxStatOK; }
    if (!strcmp(a, kOfxActionDestroyInstance)) { delete inst(e); OfxPropertySetHandle p; gE->getPropertySet(e, &p); gP->propSetPointer(p, kOfxPropInstanceData, 0, nullptr); return kOfxStatOK; }
    if (!strcmp(a, kOfxImageEffectActionRender)) return render(e, in);
    if (!strcmp(a, kOfxActionInstanceChanged)) return changed(e, in);
  } catch (const std::bad_alloc &) { return kOfxStatErrMemory; } catch (...) { return kOfxStatFailed; }
  return kOfxStatReplyDefault;
}
void setHost(OfxHost *h) { gHost = h; }
OfxPlugin gPlugin = {kOfxImageEffectPluginApi, 1, PID, 1, 1, setHost, entry};
}
OfxExport int OfxGetNumberOfPlugins(void) { return 1; }
OfxExport OfxPlugin *OfxGetPlugin(int i) { return i == 0 ? &gPlugin : nullptr; }
