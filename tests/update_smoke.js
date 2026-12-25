// Clicks through a real update in the installed app. node tests/update_smoke.js <exe> <expected version>
const { _electron } = require("../app/node_modules/playwright-core");
const { execFileSync } = require("child_process");
const [exe, want] = process.argv.slice(2);
const installed = () => { try { return execFileSync("powershell", ["-Command", `(Get-Item '${exe}').VersionInfo.ProductVersion`]).toString().trim(); } catch { return "missing"; } };
(async () => {
  console.log("before:", installed());
  const app = await _electron.launch({ executablePath: exe });
  app.process().stderr.on("data", (d) => process.stderr.write(d));
  const w = await app.firstWindow();
  w.setDefaultTimeout(240000);
  // GitHub can take a minute to list a release that was just published, so ask again until it shows.
  for (let i = 0; i < 20 && !(await w.isVisible(`text=Update to ${want}`)); i++) { await w.waitForTimeout(15000); await w.click("text=/^Version /", { timeout: 2000 }).catch(() => {}); await w.waitForTimeout(3000); }
  await w.click(`text=Update to ${want}`);
  await w.click("text=Restart to update");
  for (let i = 0; i < 60; i++) {
    await new Promise((r) => setTimeout(r, 5000));
    if (installed().startsWith(want)) { console.log("after:", installed()); process.exit(0); }
  }
  console.error("still on", installed());
  process.exit(1);
})().catch((e) => { console.error(e); process.exit(1); });
