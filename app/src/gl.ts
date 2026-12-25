import type { Frame } from "./api";
const VS = `#version 300 es
out vec2 uv; uniform vec4 box; void main(){ vec2 p = vec2(gl_VertexID & 1, gl_VertexID >> 1); uv = box.xy + vec2(p.x, 1. - p.y) * box.zw; gl_Position = vec4(p * 2. - 1., 0, 1); }`;
const FS = `#version 300 es
precision highp float; precision highp sampler3D;
in vec2 uv; out vec4 o; uniform sampler2D img; uniform sampler3D lut; uniform float n, split, warn;
void main(){ vec3 c = texture(img, uv).rgb; bool after = uv.x >= split; if (after) c = texture(lut, (c * (n - 1.) + .5) / n).rgb;
  if (warn > .5 && after) { bool stripe = mod(gl_FragCoord.x + gl_FragCoord.y, 10.) < 5.; float hi = max(c.r, max(c.g, c.b)); if (hi > .985 && stripe) c = vec3(1., .15, .2); else if (hi < .012 && stripe) c = vec3(.25, .4, 1.); }
  o = vec4(c, 1); }`;

/** Draws a frame or a playing video through a 3D LUT on the graphics card. The same LUT is what exports use. */
export class Painter {
  private gl!: WebGL2RenderingContext;
  private img!: WebGLTexture; private lut!: WebGLTexture; private u!: Record<string, WebGLUniformLocation>;
  private f: Frame | null = null; private l: { d: Float32Array; n: number } | null = null;
  split = 0.5; warn = false; box: [number, number, number, number] = [0, 0, 1, 1]; ok = true;
  onRestore = () => {};
  constructor(readonly canvas: HTMLCanvasElement) {
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.ok = false; });
    canvas.addEventListener("webglcontextrestored", () => { this.init(); if (this.f) this.setFrame(this.f, canvas.width); if (this.l) this.setLut(this.l.d, this.l.n); this.draw(); this.onRestore(); });
    this.init();
  }
  private init() {
    const gl = this.canvas.getContext("webgl2", { alpha: false, preserveDrawingBuffer: true, antialias: false });
    if (!gl) throw new Error("Your graphics driver doesn't support WebGL 2. Update it and restart Gurt Color.");
    this.gl = gl;
    const p = gl.createProgram()!;
    for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]] as const) { const x = gl.createShader(t)!; gl.shaderSource(x, s); gl.compileShader(x); gl.attachShader(p, x); }
    gl.linkProgram(p); gl.useProgram(p);
    this.u = Object.fromEntries(["img", "lut", "n", "split", "warn", "box"].map((k) => [k, gl.getUniformLocation(p, k)!]));
    gl.uniform1i(this.u.img, 0); gl.uniform1i(this.u.lut, 1);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
    const tex = (unit: number, target: number) => { const t = gl.createTexture()!; gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(target, t); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(target, k, gl.LINEAR); for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(target, k, gl.CLAMP_TO_EDGE); return t; };
    this.img = tex(0, gl.TEXTURE_2D); this.lut = tex(1, gl.TEXTURE_3D); this.ok = true;
  }
  private fit(width: number, w: number, h: number) {
    const height = Math.max(1, Math.round((width * h) / w));
    if (this.canvas.width !== width || this.canvas.height !== height) { this.canvas.width = width; this.canvas.height = height; }
    this.gl.viewport(0, 0, width, height);
    this.gl.activeTexture(this.gl.TEXTURE0); this.gl.bindTexture(this.gl.TEXTURE_2D, this.img);
  }
  setFrame(f: Frame, width = f.w) {
    const gl = this.gl; this.f = f; this.fit(width, f.w, f.h);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, f.w, f.h, 0, gl.RGB, gl.UNSIGNED_BYTE, f.rgb);
  }
  setVideo(v: HTMLVideoElement, width = v.videoWidth) {
    const gl = this.gl; this.f = null; this.fit(width, v.videoWidth, v.videoHeight);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, gl.RGB, gl.UNSIGNED_BYTE, v);
  }
  setLut(d: Float32Array, n: number) {
    const gl = this.gl; this.l = { d, n };
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_3D, this.lut);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB16F, n, n, n, 0, gl.RGB, gl.FLOAT, d);
  }
  get currentLut() { return this.l; }
  draw() {
    const gl = this.gl; if (!this.ok || !this.l) return;
    gl.uniform1f(this.u.n, this.l.n); gl.uniform1f(this.u.split, this.split); gl.uniform1f(this.u.warn, this.warn ? 1 : 0); gl.uniform4fv(this.u.box, this.box);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  read(): { w: number; h: number; px: Uint8Array } {
    const gl = this.gl, w = this.canvas.width, h = this.canvas.height, px = new Uint8Array(w * h * 4);
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
    return { w, h, px };
  }
}
let small: Painter | null = null;
/** One shared off-screen painter for every small picture, so there is never more than a handful of GPU contexts. */
export const shared = () => (small ??= new Painter(document.createElement("canvas")));
/** Paint a small graded picture onto a normal canvas. split 0 = graded, 1 = as recorded. */
export function paintSmall(to: HTMLCanvasElement, f: Frame, lut: Float32Array, n: number, split = 0, width = 224) {
  const p = shared(); p.split = split; p.setFrame(f, Math.min(width, f.w * 2)); p.setLut(lut, n); p.draw();
  to.width = p.canvas.width; to.height = p.canvas.height;
  to.getContext("2d")!.drawImage(p.canvas, 0, 0);
}
