"""Writes the plugin's look table from the engine's looks.json, so both always match."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
tags = ["night", "golden", "snow", "green", "sky", "dirt", "overcast", "indoor", "bright", "road"]
arr = lambda v: "{" + ",".join(f"{x:.6f}f" for x in v) + "}"
d, v = ["detail", "texture", "sharpen", "highlights", "shadows", "noise"], ["amount", "x", "y", "radius", "feather", "aspect", "round", "highlights", "shadows"]
home = {"highlights": 40, "shadows": 30, "noise": 30}, {"x": 50, "y": 50, "radius": 75, "feather": 60, "highlights": 30}
layer = lambda k: arr([{**home[i], **k.get("layers", {}).get(n, {})}.get(a, 0) for i, (n, l) in enumerate((("detail", d), ("vignette", v))) for a in l])
rows = [f'{{"{k["name"]}",{arr(k["lift"])},{arr(k["gamma"])},{arr(k["gain"])},{k["con"]:.6f}f,{k["sat"]:.6f}f,{len(k["hues"])},'
        f'{{{",".join(arr(h) for h in k["hues"]) or "{0,0,0,0}"}}},{arr([k["aff"].get(t, 0) for t in tags])},{layer(k)}}},'
        for k in json.loads((root / "engine/gurt_engine/looks.json").read_text("utf-8"))]
(root / "ofx_plugin/looks.inc").write_text("\n".join(rows) + "\n")
