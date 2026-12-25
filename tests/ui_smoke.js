// Uses the real app end to end: add a clip, scan, export, check that the panel closes. node tests/ui_smoke.js <exe or empty> <shots folder>
const { _electron } = require("../app/node_modules/playwright-core");
const fs = require("fs"), os = require("os"), path = require("path");
(async () => {
  const [exe, shots] = [process.argv[2], path.resolve(process.argv[3] || "shots")], tmp = fs.mkdtempSync(path.join(os.tmpdir(), "gurt-ui-")), root = path.resolve(__dirname, "..");
  fs.mkdirSync(shots, { recursive: true });
  const app = await _electron.launch({ executablePath: exe || require("../app/node_modules/electron"), args: [...(exe ? [] : [path.join(root, "app")]), ...(process.platform === "linux" ? ["--no-sandbox"] : []), `--user-data-dir=${path.join(tmp, "user")}`], env: { ...process.env, GURT_DATA: path.join(tmp, "data") } });
  app.process().stderr.on("data", (d) => process.stderr.write(d));
  const w = await app.firstWindow();
  w.setDefaultTimeout(90000);
  const pick = (p) => app.evaluate(({ dialog }, p) => { dialog.showOpenDialog = async () => ({ canceled: false, filePaths: p }); }, p);
  try {
    await w.waitForSelector("text=Drop your footage here");
    await pick([path.join(root, "data", "desert_ilog_sample.mp4")]);
    await w.click("nav >> text=Add clips");
    await w.waitForSelector(".look >> nth=3");
    await w.click("text=Scan scene");
    await w.waitForSelector(".toast");
    await w.waitForTimeout(1500);
    await w.screenshot({ path: path.join(shots, "main.png") });
    const lit = await w.evaluate(() => { const c = document.querySelector(".stage canvas"), x = document.createElement("canvas"); x.width = c.width; x.height = c.height; const g = x.getContext("2d"); g.drawImage(c, 0, 0); return [...g.getImageData(c.width - 90, 40, 1, 1).data]; });
    if (lit[0] + lit[1] + lit[2] < 30) throw new Error("the preview is black: " + lit);
    await w.click("text=Export video");
    await pick([tmp]);
    await w.click(".path");
    await w.click(".sheet >> text=1080p");
    await w.click(".acts .go");
    await w.waitForSelector(".sheet", { state: "detached", timeout: 240000 });
    const out = fs.readdirSync(tmp).filter((f) => f.endsWith(".mp4"));
    if (out.length !== 1) throw new Error("expected one export, got " + out);
    console.log("ui ok:", out[0], "| preview", lit.join(","), "|", (await w.textContent(".status")).trim());
  } catch (e) { await w.screenshot({ path: path.join(shots, "failure.png") }).catch(() => {}); console.error(e); process.exitCode = 1; }
  await app.close();
})();
