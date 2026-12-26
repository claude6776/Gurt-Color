// Version 3 end to end: masks, tracking, scenes, parts, comparing, storage, and that the live picture equals the export renderer.
// node tests/ui_v3.js <exe or empty> <shots folder> <clip> [log|std]
const { _electron } = require("../app/node_modules/playwright-core");
const fs = require("fs"), os = require("os"), path = require("path");
(async () => {
  const [exe, shots, clip] = [process.argv[2], path.resolve(process.argv[3] || "shots"), path.resolve(process.argv[4])], tmp = fs.mkdtempSync(path.join(os.tmpdir(), "gurt-v3-")), root = path.resolve(__dirname, "..");
  fs.mkdirSync(shots, { recursive: true });
  const app = await _electron.launch({ executablePath: exe || require("../app/node_modules/electron"), args: [...(exe ? [] : [path.join(root, "app")]), ...(process.platform === "linux" ? ["--no-sandbox"] : []), `--user-data-dir=${path.join(tmp, "user")}`], env: { ...process.env, GURT_DATA: path.join(tmp, "data") } });
  const w = await app.firstWindow(); w.setDefaultTimeout(180000); await w.setViewportSize({ width: 1500, height: 930 });
  w.on("pageerror", (e) => { console.error("page error", e); process.exitCode = 1; }); w.on("console", (m) => m.type() === "error" && console.error("console:", m.text()));
  const shot = (n) => w.screenshot({ path: path.join(shots, n + ".png") }), must = (ok, why) => { if (!ok) throw new Error(why); }, log = (...a) => console.log(...a);
  const pick = (...p) => app.evaluate(({ dialog }, p) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: p }); }, p);
  /** Biggest and mean difference between what's on screen and the engine's finished frame. */
  const parity = async (what) => {
    await w.waitForTimeout(1500);
    const r = await w.evaluate(async () => {
      const s = window.gurtState(), c = s.clips.find((x) => x.path === s.sel), v = document.querySelector(".view"), t = s.time;
      const e = (await window.gurt.call("still", { path: c.path, t, grade: c.grade, cuts: c.cuts, curve: c.curve, width: v.width })).ok, want = Uint8Array.from(atob(e.rgb), (x) => x.charCodeAt(0));
      const q = document.createElement("canvas"); q.width = v.width; q.height = v.height; const g = q.getContext("2d"); g.drawImage(v, 0, 0); const have = g.getImageData(0, 0, q.width, q.height).data;
      if (q.width !== e.w || q.height !== e.h) return { size: [q.width, q.height, e.w, e.h] };
      let sum = 0, over = 0, n = 0; for (let i = 0, j = 0; i < have.length; i += 4, j += 3) for (let k = 0; k < 3; k++) { const d = Math.abs(have[i + k] - want[j + k]); sum += d; n++; if (d > 6) over++; }
      return { mean: sum / n, over: over / n };
    });
    log(`preview vs export, ${what}:`, JSON.stringify(r)); must(r.mean < 0.8 && r.over < 0.004, `the preview doesn't match the export for ${what}`);
  };
  const seek = async (f) => { await w.evaluate((f) => { const e = document.querySelector("#time"); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, f * +e.max); e.dispatchEvent(new Event("input", { bubbles: true })); }, f); await w.waitForTimeout(900); };
  const slide = (id, v) => w.evaluate(([id, v]) => { const e = document.getElementById(id); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(e, v); e.dispatchEvent(new Event("input", { bubbles: true })); }, [id, v]);
  const at = async (u, v) => { const b = await w.locator(".view").first().boundingBox(); return [b.x + u * b.width, b.y + v * b.height]; };
  const drag = async (a, b) => { await w.mouse.move(...(await at(...a))); await w.mouse.down(); for (let i = 1; i <= 8; i++) await w.mouse.move(...(await at(a[0] + ((b[0] - a[0]) * i) / 8, a[1] + ((b[1] - a[1]) * i) / 8))); await w.mouse.up(); await w.waitForTimeout(300); };
  const masks = () => w.evaluate(() => { const s = window.gurtState(), c = s.clips[0]; return c.grade.masks.map((m) => ({ kind: m.kind, track: m.track, keys: m.keys.length, name: m.name })); });
  const idle = () => w.waitForFunction(() => !window.gurtState().job, null, { timeout: 600000 });
  try {
    await w.waitForSelector("text=Drop your ride here"); await pick(clip); await w.click("nav >> text=Add clips"); await w.waitForFunction(() => document.querySelectorAll(".clip.ready").length === 1); await w.waitForSelector(".look >> nth=3"); await w.waitForTimeout(1500);
    await w.click('[aria-label^="Before and after line"]'); await parity("a plain grade");
    await w.click('.look:has-text("Gurt Trail Pro") .main'); await w.waitForFunction(() => window.gurtState().clips[0].grade.look === "Gurt Trail Pro"); await w.waitForTimeout(800); await idle(); await shot("v3-look"); await parity("Trail Pro with its layers");
    must((await masks()).some((m) => m.kind === "sky" && m.track), "the sky mask didn't find a horizon by itself");
    await w.click('[aria-label="What to grade"] >> text=Areas'); await w.click(".tools >> text=Ellipse"); await drag([0.5, 0.75], [0.7, 0.95]); await slide("m-exposure", 25); await slide("m-saturation", 20); await w.waitForTimeout(700); await shot("v3-mask"); await parity("an ellipse");
    await w.click(".tools >> text=Paint"); await drag([0.2, 0.3], [0.4, 0.45]); await w.click(".hint >> text=Done"); await slide("m-exposure", -20); await parity("a painted mask");
    await w.click(".tools >> text=Outline"); for (const p of [[0.1, 0.6], [0.3, 0.6], [0.3, 0.9], [0.1, 0.9], [0.1, 0.6]]) { await w.mouse.click(...(await at(...p))); await w.waitForTimeout(80); } await slide("m-warmth", 30); await parity("an outlined mask");
    const names = (await masks()).map((m) => m.name); log("masks:", names.join(", ")); must(["Ellipse", "Painted", "Outline"].every((n) => names.includes(n)), "a mask is missing");
    if (await w.isEnabled("text=Find subjects")) { await w.click("text=Find subjects"); await w.waitForTimeout(300); await w.waitForFunction(() => [...document.querySelectorAll("button")].some((b) => b.textContent === "Find subjects")); await shot("v3-subjects"); log("found:", await w.locator(".found").allInnerTexts()); }
    await w.click('.mrow:has-text("Ellipse") .main'); await w.click('button.go:has-text("Track")'); await w.waitForTimeout(500); await idle(); must((await masks()).find((m) => m.kind === "ellipse" && m.name === "Ellipse").track, "tracking didn't stick"); await shot("v3-track");
    await seek(0.8); await parity("a tracked mask later on");
    await w.click('[aria-label="What to grade"] >> text=Scenes'); await seek(0.5); await w.click("button:has-text('Split here')"); await w.waitForFunction(() => window.gurtState().clips[0].cuts.length === 1); await slide("blend", 1); await seek(0.51);
    await w.click('[aria-label="What to grade"] >> text=Whole picture'); await slide("exposure", 20); await w.waitForTimeout(500); await parity("the middle of a scene blend"); await shot("v3-scenes");
    const g = await w.evaluate(() => { const c = window.gurtState().clips[0]; return [c.grade.tweaks.exposure, c.cuts[0].grade.tweaks.exposure]; }); must(g[0] !== 20 && g[1] === 20, "editing one scene changed the other: " + g);
    await w.keyboard.press("Control+z"); await w.keyboard.press("Control+y");
    await seek(0.2); await w.locator("body").press("i"); await seek(0.35); await w.locator("body").press("o"); must((await w.evaluate(() => window.gurtState().clips[0].segments.length)) === 1, "the part wasn't added");
    await w.click("text=Keep this version"); await slide("saturation", 40); await w.click('[aria-label^="Before and after line"]'); await w.selectOption("#against", { index: 1 }); await w.waitForTimeout(1200); await shot("v3-compare");
    await w.click('[aria-label="Play (Space)"]'); await w.waitForSelector('[aria-label="Pause (Space)"]'); await w.waitForTimeout(1500);
    const fps = await w.evaluate(async () => { const v = document.querySelector("video"), a = v.getVideoPlaybackQuality(); await new Promise((r) => setTimeout(r, 2000)); const b = v.getVideoPlaybackQuality(); return [(b.totalVideoFrames - a.totalVideoFrames) / 2, (b.droppedVideoFrames - a.droppedVideoFrames) / 2]; }); log("playing with masks, frames a second and dropped (software graphics here):", fps.join(", ")); await shot("v3-play"); await w.click('[aria-label="Pause (Space)"]', { timeout: 3000 }).catch(() => {});
    await w.click(".status >> text=Storage"); await w.waitForSelector(".sheet"); await shot("v3-storage"); await w.click("text=Clear unused copies"); await w.waitForTimeout(500); await w.click(".sheet >> text=Done");
    await w.click('[aria-label="View"] >> text=Review'); await w.click("text=Check every clip"); await w.waitForFunction(() => !window.gurtState().checking && window.gurtState().clips[0].qc); await w.waitForTimeout(1500); await shot("v3-review"); log("check:", JSON.stringify(await w.evaluate(() => window.gurtState().clips[0].qc.map((q) => q.text))));
    await w.click("text=Export ride"); await pick(tmp); await w.click(".path"); await w.click(".sheet >> text=1080p"); await shot("v3-export"); await w.click(".acts .go"); await w.waitForSelector(".sheet", { state: "detached", timeout: 900000 });
    const out = fs.readdirSync(tmp).filter((f) => f.endsWith(".mp4")); must(out.length === 1, "expected one part, got " + out); log("exported", out[0]);
    const saved = path.join(tmp, "v3.gurtcolor"); await app.evaluate(({ dialog }, p) => { dialog.showSaveDialog = async () => ({ canceled: false, filePath: p }); }, saved); await w.keyboard.press("Control+s"); await w.waitForSelector("text=Project saved"); const j = JSON.parse(fs.readFileSync(saved, "utf8")); must(j.version === 3 && j.clips[0].cuts.length === 1 && j.clips[0].segments.length === 1, "the project is missing something");
    log("ui v3 ok");
  } catch (e) { await shot("v3-failure").catch(() => {}); console.error(e); process.exitCode = 1; }
  await app.close();
})();
