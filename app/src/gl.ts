import type { Frame } from "./api";
import { MASK_N, Numbers } from "./spatial";

const VS = `#version 300 es
out vec2 uv; uniform vec4 box; uniform float flip; void main(){ vec2 p = vec2(gl_VertexID & 1, gl_VertexID >> 1); uv = box.xy + vec2(p.x, flip > .5 ? 1. - p.y : p.y) * box.zw; gl_Position = vec4(p * 2. - 1., 0, 1); }`;
const HEAD = `#version 300 es
precision highp float; precision highp sampler3D; precision highp sampler2DArray; in vec2 uv; out vec4 o;
float sm(float a, float b, float x){ float t = clamp((x - a) / (b - a), 0., 1.); return t * t * (3. - 2. * t); }
float lum(vec3 c){ return dot(c, vec3(.2126, .7152, .0722)); }
float power(vec2 q, float n){ q = abs(q); if (n == 2.) return length(q); float M = max(max(q.x, q.y), 1e-6); return M * pow(1. + pow(min(q.x, q.y) / M, n), 1. / n); }
`;
// Same steps as native/gurt_core.h
const MASKS = `
uniform sampler2D img; uniform sampler3D lut; uniform sampler2DArray ras; uniform float n, cubes, aspect; uniform vec4 mk[120]; uniform int count;
vec3 cell(ivec3 p, int k){ return texelFetch(lut, ivec3(p.xy, p.z + k * int(n)), 0).rgb; }
vec3 look(vec3 c, float kf){ int k = int(kf); vec3 p = clamp(c, 0., 1.) * (n - 1.), b = min(floor(p), n - 2.), f = p - b; ivec3 i = ivec3(b), u, v;
  if (f.r > f.g) { if (f.g > f.b) { u = ivec3(1,0,0); v = ivec3(1,1,0); } else if (f.r > f.b) { u = ivec3(1,0,0); v = ivec3(1,0,1); } else { u = ivec3(0,0,1); v = ivec3(1,0,1); } }
  else { if (f.b > f.g) { u = ivec3(0,0,1); v = ivec3(0,1,1); } else if (f.b > f.r) { u = ivec3(0,1,0); v = ivec3(0,1,1); } else { u = ivec3(0,1,0); v = ivec3(1,1,0); } }
  float x = max(f.r, max(f.g, f.b)), z = min(f.r, min(f.g, f.b)), y = f.r + f.g + f.b - x - z;
  return cell(i, k) * (1. - x) + cell(i + u, k) * (x - y) + cell(i + v, k) * (y - z) + cell(i + 1, k) * z; }
float weight(int i, vec2 P, vec3 s){
  vec4 a = mk[i * 5], b = mk[i * 5 + 1], c = mk[i * 5 + 2], d = mk[i * 5 + 3]; float kind = a.x, ang = b.x, w; float co = cos(ang), si = sin(ang), f = c.x;
  if (kind < 1.5) { vec2 e = P - a.yz, q = vec2(e.x * co + e.y * si, -e.x * si + e.y * co) / max(a.w, 1e-4);
    if (kind < .5) w = 1. - sm(1. - f, 1. + f, power(q / b.yz, b.w)); else w = texture(ras, vec3((q.x + d.x) / aspect, q.y + d.y, c.w)).r; }
  else { float h = (P.y - a.z) * co - (P.x - a.y) * si, M = max(s.r, max(s.g, s.b)), N = min(s.r, min(s.g, s.b)), e = f * .3 + .01;
    if (kind < 2.5) w = (1. - sm(-e, e, h)) * sm(d.z - .07, d.z + .05, M) * (1. - sm(.10 * d.w, .30 * d.w, s.r - s.b));
    else w = sm(-e, e, h) * (1. - sm(.06 * d.w, .16 * d.w, M - N)) * sm(.10, .20, M) * (1. - sm(d.z, d.z + .1, M)); }
  if (c.z > .5) w = 1. - w; return w * c.y; }
vec4 graded(vec2 at){ vec3 s = texture(img, at).rgb, g = look(s, 0.), r = g; float k = 0.; vec2 P = vec2(at.x * aspect, at.y);
  for (int i = 0; i < count; i++) { float w = weight(i, P, s); if (w < 1e-4) continue; r += (look(s, float(i) + 1.) - g) * w; k += w * mk[i * 5 + 4].x; }
  return vec4(clamp(r, 0., 1.), k); }
`;
const END = `
uniform float split, warn, vig[10]; uniform int tint;
vec3 edges(vec3 c, vec2 at){ if (vig[9] < .5) return c; float l = lum(c), z = sm(1. - vig[6], 1. + vig[6], power((vec2(at.x * aspect, at.y) - vec2(vig[1], vig[2])) / vec2(vig[3], vig[4]), vig[5])) * (1. - vig[7] * sm(.55, 1., l)) * (1. - vig[8] * (1. - sm(0., .25, l))); return clamp(c * (1. - vig[0] * z), 0., 1.); }
void finish(vec3 c, vec2 at){ bool after = at.x >= split; if (!after) c = texture(img, at).rgb;
  if (after && tint >= 0) { float w = weight(tint, vec2(at.x * aspect, at.y), texture(img, at).rgb); c = mix(c, mix(vec3(lum(c)), vec3(1., .16, .28), .62), w * .72); }
  if (warn > .5 && after) { bool stripe = mod(gl_FragCoord.x + gl_FragCoord.y, 10.) < 5.; float hi = max(c.r, max(c.g, c.b)); if (hi > .985 && stripe) c = vec3(1., .15, .2); else if (hi < .012 && stripe) c = vec3(.25, .4, 1.); }
  o = vec4(c, 1); }
`;
const DIRECT = HEAD + MASKS + END + `void main(){ finish(edges(graded(uv).rgb, uv), uv); }`;
const STORE = HEAD + MASKS + `void main(){ o = graded(uv); }`;
const DOWN = HEAD + `uniform sampler2D src; uniform vec2 px; uniform int f; void main(){ vec2 base = floor(gl_FragCoord.xy) * float(f); float s = 0., k = 0.; vec2 top = 1. / px; for (int j = 0; j < f; j++) for (int i = 0; i < f; i++) { vec2 q = base + vec2(i, j); if (q.x < top.x && q.y < top.y) { s += lum(texelFetch(src, ivec2(q), 0).rgb); k += 1.; } } s /= max(k, 1.); o = vec4(s, s * s, 0, 1); }`;
const BLUR = HEAD + `uniform sampler2D src; uniform ivec2 dir; uniform int r; void main(){ ivec2 at = ivec2(gl_FragCoord.xy), top = textureSize(src, 0); vec4 s = vec4(0); float k = 0.; for (int i = -r; i <= r; i++) { ivec2 q = at + dir * i; if (q.x < 0 || q.y < 0 || q.x >= top.x || q.y >= top.y) continue; s += texelFetch(src, q, 0); k += 1.; } o = s / k; }`;
const COEF = HEAD + `uniform sampler2D src; uniform float eps, ng; void main(){ vec4 m = texelFetch(src, ivec2(gl_FragCoord.xy), 0); float v = max(0., m.g - m.r * m.r), a = v / (v + eps); o = vec4(a, m.r * (1. - a), v / (v + ng), 1); }`;
const FINAL = HEAD + MASKS + END + `
uniform sampler2D pic, c1, c2; uniform float det[7]; uniform vec2 px, s1, s2;
float soft(float d, float c){ return d * d * d / (d * d + c); }
void main(){ vec4 p = texture(pic, uv); vec3 c = p.rgb; float l = lum(c), keep = sm(0., .02 + .30 * det[4], l) * (1. - sm(.98 - .38 * det[3], 1., l)), core = .0015 + .015 * det[5], q = core * core, add = 0., k = det[0] + p.a;
  if (k != 0.) { vec3 g = texture(c1, uv * s1).rgb; add += k * g.b * soft(l - (g.r * l + g.g), q); }
  if (det[1] != 0.) { vec3 g = texture(c2, uv * s2).rgb; add += det[1] * g.b * soft(l - (g.r * l + g.g), q); }
  if (det[2] != 0.) { float m = 0.; m += lum(texture(pic, uv + vec2(px.x, 0)).rgb) + lum(texture(pic, uv - vec2(px.x, 0)).rgb) + lum(texture(pic, uv + vec2(0, px.y)).rgb) + lum(texture(pic, uv - vec2(0, px.y)).rgb); add += det[2] * soft(l - m / 4., q); }
  c = clamp(c * (l > 1e-4 ? clamp((l + add * keep) / l, .25, 4.) : 1.), 0., 1.); finish(edges(c, uv), uv); }`;

type Prog = { p: WebGLProgram; u: Record<string, WebGLUniformLocation | null> };
type Target = { t: WebGLTexture; f: WebGLFramebuffer; w: number; h: number };
const none: Numbers = { table: new Float32Array(MASK_N), count: 0, det: [0, 0, 0, 0, 0, 0, 0], vig: [0, 0, 0, 1, 1, 2, 0.5, 0, 0, 0] };

/** Draws a frame or a playing video through the grade on the graphics card: LUTs, masks, detail and vignette. Same math as exports. */
export class Painter {
  private gl!: WebGL2RenderingContext;
  private img!: WebGLTexture; private lut!: WebGLTexture; private ras!: WebGLTexture; private prog: Record<string, Prog> = {}; private pool: Record<string, Target> = {};
  private f: Frame | null = null; private l: { d: Float32Array; n: number; k: number } | null = null; private r: { d: Uint8Array; w: number; h: number; k: number } | null = null;
  private sw = 1; private sh = 1; private deep = true; private fine = true; // half floats are too coarse for the variance the detail filter needs
  split = 0.5; warn = false; box: [number, number, number, number] = [0, 0, 1, 1]; ok = true; numbers: Numbers = none; tint = -1;
  onRestore = () => {};
  constructor(readonly canvas: HTMLCanvasElement) {
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.ok = false; });
    canvas.addEventListener("webglcontextrestored", () => { this.prog = {}; this.pool = {}; this.init(); if (this.f) this.setFrame(this.f, canvas.width); if (this.l) this.setLut(this.l.d, this.l.n, this.l.k); if (this.r) this.setRasters(this.r.d, this.r.w, this.r.h, this.r.k); this.draw(); this.onRestore(); });
    this.init();
  }
  private use(name: string, src: string): Prog {
    const gl = this.gl; let q = this.prog[name];
    if (!q) {
      const p = gl.createProgram()!;
      for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, src]] as const) { const x = gl.createShader(t)!; gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error("Shader: " + gl.getShaderInfoLog(x)); gl.attachShader(p, x); }
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error("Shader: " + gl.getProgramInfoLog(p));
      q = this.prog[name] = { p, u: {} }; gl.useProgram(p);
      ["img", "lut", "ras", "src", "pic", "c1", "c2"].forEach((k, i) => gl.uniform1i(gl.getUniformLocation(p, k), i));
    }
    gl.useProgram(q.p); return q;
  }
  private at(q: Prog, k: string) { return k in q.u ? q.u[k] : (q.u[k] = this.gl.getUniformLocation(q.p, k)); }
  private init() {
    const gl = this.canvas.getContext("webgl2", { alpha: false, preserveDrawingBuffer: true, antialias: false });
    if (!gl) throw new Error("Your graphics driver doesn't support WebGL 2. Update it and restart Gurt Color.");
    this.gl = gl; const full = !!gl.getExtension("EXT_color_buffer_float"); this.deep = full || !!gl.getExtension("EXT_color_buffer_half_float"); this.fine = full && !!gl.getExtension("OES_texture_float_linear");
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
    this.img = this.tex(0, gl.TEXTURE_2D); this.lut = this.tex(1, gl.TEXTURE_3D); this.ras = this.tex(2, gl.TEXTURE_2D_ARRAY);
    gl.texImage3D(gl.TEXTURE_2D_ARRAY, 0, gl.R8, 1, 1, 1, 0, gl.RED, gl.UNSIGNED_BYTE, new Uint8Array(1)); this.ok = true;
  }
  private tex(unit: number, target: number) {
    const gl = this.gl, t = gl.createTexture()!; gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(target, t);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(target, k, gl.LINEAR); for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(target, k, gl.CLAMP_TO_EDGE); return t;
  }
  private target(name: string, w: number, h: number, fine = false): Target {
    const gl = this.gl; let q = this.pool[name];
    if (!q || q.w !== w || q.h !== h) {
      if (q) { gl.deleteTexture(q.t); gl.deleteFramebuffer(q.f); }
      const t = this.tex(7, gl.TEXTURE_2D); gl.texImage2D(gl.TEXTURE_2D, 0, fine && this.fine ? gl.RGBA32F : this.deep ? gl.RGBA16F : gl.RGBA8, w, h, 0, gl.RGBA, fine && this.fine ? gl.FLOAT : this.deep ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, null);
      const f = gl.createFramebuffer()!; gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); q = this.pool[name] = { t, f, w, h };
    }
    return q;
  }
  private bind(unit: number, t: WebGLTexture) { this.gl.activeTexture(this.gl.TEXTURE0 + unit); this.gl.bindTexture(this.gl.TEXTURE_2D, t); }
  private fit(width: number, w: number, h: number) {
    const height = Math.max(1, Math.round((width * h) / w));
    if (this.canvas.width !== width || this.canvas.height !== height) { this.canvas.width = width; this.canvas.height = height; }
    this.sw = w; this.sh = h; this.bind(0, this.img);
  }
  setFrame(f: Frame, width = f.w) {
    const gl = this.gl; this.f = f; this.fit(width, f.w, f.h);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, f.w, f.h, 0, gl.RGB, gl.UNSIGNED_BYTE, f.rgb);
  }
  setVideo(v: HTMLVideoElement, width = v.videoWidth) {
    const gl = this.gl; this.f = null; this.fit(width, v.videoWidth, v.videoHeight);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, v);
  }
  /** k cubes, one after another: the whole picture first, then one per mask. */
  setLut(d: Float32Array, n: number, k = 1) {
    const gl = this.gl; if (this.l && this.l.d === d && this.l.k === k) return; this.l = { d, n, k };
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_3D, this.lut);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB16F, n, n, n * k, 0, gl.RGB, gl.FLOAT, d);
  }
  setRasters(d: Uint8Array, w: number, h: number, k: number) {
    const gl = this.gl; if (this.r?.d === d) return; this.r = { d, w, h, k };
    gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D_ARRAY, this.ras);
    gl.texImage3D(gl.TEXTURE_2D_ARRAY, 0, gl.R8, w, h, k, 0, gl.RED, gl.UNSIGNED_BYTE, d);
  }
  get currentLut() { return this.l; }
  private common(q: Prog) {
    const gl = this.gl, N = this.numbers; gl.uniform1f(this.at(q, "n"), this.l!.n); gl.uniform1f(this.at(q, "cubes"), this.l!.k); gl.uniform1f(this.at(q, "aspect"), this.sw / this.sh);
    gl.uniform1i(this.at(q, "count"), N.count); if (N.table.length) gl.uniform4fv(this.at(q, "mk"), N.table);
  }
  private pass(q: Prog, t: Target | null, w: number, h: number, flip: boolean, box: number[] = [0, 0, 1, 1]) {
    const gl = this.gl; gl.bindFramebuffer(gl.FRAMEBUFFER, t ? t.f : null); gl.viewport(0, 0, w, h); gl.uniform4fv(this.at(q, "box"), box); gl.uniform1f(this.at(q, "flip"), flip ? 1 : 0); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  private guided(name: string, pic: Target, across: number, r: number, eps: number, noise: number): { t: Target; s: number[] } {
    const gl = this.gl, f = Math.max(1, Math.round(pic.w / across)), w = Math.ceil(pic.w / f), h = Math.ceil(pic.h / f), a = this.target(name + "a", w, h, true), b = this.target(name + "b", w, h, true);
    let q = this.use("down", DOWN); this.bind(3, pic.t); gl.uniform2f(this.at(q, "px"), 1 / pic.w, 1 / pic.h); gl.uniform1i(this.at(q, "f"), f); this.pass(q, a, w, h, false);
    const blur = () => { const z = this.use("blur", BLUR); gl.uniform1i(this.at(z, "r"), r); this.bind(3, a.t); gl.uniform2i(this.at(z, "dir"), 1, 0); this.pass(z, b, w, h, false); this.bind(3, b.t); gl.uniform2i(this.at(z, "dir"), 0, 1); this.pass(z, a, w, h, false); };
    blur(); q = this.use("coef", COEF); this.bind(3, a.t); gl.uniform1f(this.at(q, "eps"), eps); gl.uniform1f(this.at(q, "ng"), (0.006 + 0.02 * noise) ** 2); this.pass(q, b, w, h, false);
    const z = this.use("blur", BLUR); gl.uniform1i(this.at(z, "r"), r); this.bind(3, b.t); gl.uniform2i(this.at(z, "dir"), 1, 0); this.pass(z, a, w, h, false); this.bind(3, a.t); gl.uniform2i(this.at(z, "dir"), 0, 1); this.pass(z, b, w, h, false);
    return { t: b, s: [pic.w / (w * f), pic.h / (h * f)] };
  }
  private render(out: Target | null, w: number, h: number, box: number[], split: number, warn: boolean, tint: number) {
    const gl = this.gl, N = this.numbers; if (!this.ok || !this.l) return;
    const detail = this.deep && N.det[6] > 0.5; let q: Prog;
    if (detail) {
      const pic = this.target("pic", this.sw, this.sh); q = this.use("store", STORE); this.common(q); this.pass(q, pic, this.sw, this.sh, false);
      const one = this.guided("d", pic, 480, 10, 0.0036, N.det[5]), two = N.det[1] ? this.guided("t", pic, 1440, 4, 0.0025, N.det[5]) : one;
      q = this.use("final", FINAL); this.bind(4, pic.t); this.bind(5, one.t.t); this.bind(6, two.t.t); gl.uniform1fv(this.at(q, "det"), N.det); const st = Math.max(1, Math.round(this.sw / 1920));
      gl.uniform2f(this.at(q, "px"), st / this.sw, st / this.sh); gl.uniform2fv(this.at(q, "s1"), one.s); gl.uniform2fv(this.at(q, "s2"), two.s);
    } else q = this.use("direct", DIRECT);
    this.common(q); gl.uniform1f(this.at(q, "split"), split); gl.uniform1f(this.at(q, "warn"), warn ? 1 : 0); gl.uniform1i(this.at(q, "tint"), tint); gl.uniform1fv(this.at(q, "vig"), N.vig);
    this.pass(q, out, w, h, true, box);
  }
  draw() { this.render(null, this.canvas.width, this.canvas.height, this.box, this.split, this.warn, this.tint < this.numbers.count ? this.tint : -1); }
  read(): { w: number; h: number; px: Uint8Array } {
    const gl = this.gl, w = this.canvas.width, h = this.canvas.height, px = new Uint8Array(w * h * 4); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
    return { w, h, px };
  }
  /** The whole finished picture, small, without the line, zoom or overlays. For scopes. */
  sample(w = 256): { w: number; h: number; px: Uint8Array } | null {
    const gl = this.gl; if (!this.ok || !this.l) return null; const h = Math.max(1, Math.round((w * this.sh) / this.sw)), px = new Uint8Array(w * h * 4);
    let q = this.pool.scope; if (!q || q.w !== w || q.h !== h) { const t = this.tex(7, gl.TEXTURE_2D); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null); const f = gl.createFramebuffer()!; gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); q = this.pool.scope = { t, f, w, h }; }
    this.render(q, w, h, [0, 0, 1, 1], 0, false, -1); gl.bindFramebuffer(gl.FRAMEBUFFER, q.f); gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return { w, h, px };
  }
}
let small: Painter | null = null;
/** One shared off-screen painter for every small picture, so there is never more than a handful of GPU contexts. */
export const shared = () => (small ??= new Painter(document.createElement("canvas")));
/** Paint a small graded picture onto a normal canvas. split 0 = graded, 1 = as recorded. */
export function paintSmall(to: HTMLCanvasElement, f: Frame, lut: Float32Array, n: number, split = 0, width = 224) {
  const p = shared(); p.numbers = none; p.tint = -1; p.split = split; p.setFrame(f, Math.min(width, f.w * 2)); p.setLut(lut, n); p.draw();
  to.width = p.canvas.width; to.height = p.canvas.height;
  to.getContext("2d")!.drawImage(p.canvas, 0, 0);
}
