"""Checks the built-in I-Log estimate against Insta360's own LUT. Their file isn't in this repo; point GURT_OFFICIAL_LUT at your copy."""
import os

import numpy as np
import pytest

from gurt_engine import color

PATH = os.environ.get("GURT_OFFICIAL_LUT", "")


@pytest.mark.skipif(not os.path.isfile(PATH), reason="set GURT_OFFICIAL_LUT to Insta360's Ace Pro 2 I-Log .cube")
def test_estimate_is_close_to_insta360s_lut():
    lut, px = color.read_cube(PATH), color.lattice(33).reshape(-1, 3)
    grey, mild = np.ptp(px, axis=1) == 0, np.ptp(px, axis=1) < .25
    e = np.abs(color.estimated_ilog(px) - color.apply_lut(lut, px)) * 255
    print(f"greys {e[grey][:, 1].mean():.2f}, ordinary colors {e[mild].mean():.2f}, everything {e.mean():.2f}")
    assert e[grey][:, 1].max() < 1.5 and e[mild].mean() < 3.5
