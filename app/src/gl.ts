import type { Frame } from "./api";
const VS = `#version 300 es
out vec2 uv; void main(){ vec2 p = vec2(gl_VertexID & 1, gl_VertexID >> 1); uv = vec2(p.x, 1. - p.y); gl_Position = vec4(p * 2. - 1., 0, 1); }`;
const FS = `#version 300 es
precision highp float; precision highp sampler3D;
in vec2 uv; out vec4 o; uniform sampler2D img; uniform sampler3D lut; uniform float n, split;
void main(){ vec3 c = texture(img, uv).rgb; if (uv.x >= split) c = texture(lut, (c * (n - 1.) + .5) / n).rgb; o = vec4(c, 1); }`;

/** Draws one frame through a 3D LUT on the graphics card. */
export class Painter {
  private gl!: WebGL2RenderingContext;
  private img!: WebGLTexture; private lut!: WebGLTexture; private u!: { n: WebGLUniformLocation; split: WebGLUniformLocation };
  private f: Frame | null = null; private l: { d: Float32Array; n: number } | null = null;
  split = 0.5; ok = true;
  constructor(readonly canvas: HTMLCanvasElement) {
    canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.ok = false; });
    canvas.addEventListener("webglcontextrestored", () => { this.init(); if (this.f) this.setFrame(this.f, canvas.width); if (this.l) this.setLut(this.l.d, this.l.n); this.draw(); });
    this.init();
  }
  private init() {
    const gl = this.canvas.getContext("webgl2", { alpha: false, preserveDrawingBuffer: true, antialias: false });
    if (!gl) throw new Error("Your graphics driver doesn't support WebGL 2. Update it and restart Gurt Color.");
    this.gl = gl;
    const p = gl.createProgram()!;
    for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, FS]] as const) { const x = gl.createShader(t)!; gl.shaderSource(x, s); gl.compileShader(x); gl.attachShader(p, x); }
    gl.linkProgram(p); gl.useProgram(p);
    const loc = (n: string) => gl.getUniformLocation(p, n)!;
    gl.uniform1i(loc("img"), 0); gl.uniform1i(loc("lut"), 1); this.u = { n: loc("n"), split: loc("split") };
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    const tex = (unit: number, target: number) => { const t = gl.createTexture()!; gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(target, t); for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(target, k, gl.LINEAR); for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(target, k, gl.CLAMP_TO_EDGE); return t; };
    this.img = tex(0, gl.TEXTURE_2D); this.lut = tex(1, gl.TEXTURE_3D); this.ok = true;
  }
  setFrame(f: Frame, width = f.w) {
    const gl = this.gl; this.f = f;
    const h = Math.max(1, Math.round((width * f.h) / f.w));
    if (this.canvas.width !== width || this.canvas.height !== h) { this.canvas.width = width; this.canvas.height = h; }
    gl.viewport(0, 0, width, h);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.img);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGB8, f.w, f.h, 0, gl.RGB, gl.UNSIGNED_BYTE, f.rgb);
  }
  setLut(d: Float32Array, n: number) {
    const gl = this.gl; this.l = { d, n };
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_3D, this.lut);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB16F, n, n, n, 0, gl.RGB, gl.FLOAT, d);
    gl.uniform1f(this.u.n, n);
  }
  draw() { if (!this.ok || !this.f || !this.l) return; this.gl.uniform1f(this.u.split, this.split); this.gl.drawArrays(this.gl.TRIANGLE_STRIP, 0, 4); }
}
