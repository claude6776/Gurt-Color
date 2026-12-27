"""Looks that are more than a LUT: they can bring their own masks, vignette and detail, each still editable."""
from __future__ import annotations

import copy

from .color import BY_NAME, TWEAKS
from .spatial import clean_grade, default_detail, default_vignette, new_mask


def strip(g: dict) -> dict:
    """Take away what the previous look brought. Masks the user made stay."""
    g = copy.deepcopy(g)
    gone = {m["id"] for m in g["masks"] if m["from"] in BY_NAME or m["from"] == "reference"}
    g["masks"] = [m for m in g["masks"] if m["id"] not in gone]
    if g.get("layers"):
        g["detail"], g["vignette"], g["layers"] = default_detail(), default_vignette(), None
    if g["vignette"].get("follow") in gone:
        g["vignette"]["follow"] = None
    return g


def variant_for(look: dict, tags, shade=0.0) -> str | None:
    vs = look.get("variants") or {}
    if shade > .3 and "Deep shade" in vs:
        return "Deep shade"  # mostly under the trees, whatever the ground is
    for t in tags or []:
        for name, v in vs.items():
            if t in v["tags"]:
                return name
    return next(iter(vs), None)


def apply_look(g: dict, name: str, variant: str | None = None, *, tweaks=True) -> dict:
    """Switch to a built-in look, with its layers and lighting version."""
    k = BY_NAME[name]
    g = strip(g)
    g.update(look=name, custom=None, lut=None)
    v = (k.get("variants") or {}).get(variant or "") or {}
    if tweaks and k.get("variants"):
        g["tweaks"] = {**{a: b[2] for a, b in TWEAKS.items()}, **v.get("tweaks", {})}
    if k.get("layers"):
        l = k["layers"]
        g["detail"] = {**default_detail(), **l.get("detail", {}), **v.get("detail", {})}
        g["vignette"] = {**default_vignette(), **l.get("vignette", {}), **v.get("vignette", {})}
        for m in l.get("masks", []):
            q = new_mask(**copy.deepcopy(m))
            q["adj"] = {**new_mask()["adj"], **m.get("adj", {}), **(v.get("mask", {}) if m["kind"] == "ellipse" else {})}
            q["from"] = name
            g["masks"].append(q)
        g["layers"] = f"{name}|{variant or next(iter(k.get('variants') or {'': 0}))}"
    return clean_grade(g)
