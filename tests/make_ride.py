"""Writes a made-up ride for the UI tests: sky, sliding ground and an orange plate that bounces like a fender. python tests/make_ride.py out.mp4"""
import sys
from pathlib import Path

import numpy as np
from test_v3 import ride, write

frames, _ = ride(300)
sky = np.linspace(225, 200, 110)[:, None, None] * np.array([.86, .94, 1.0])
for f in frames:
    f[:110] = sky
write(Path(sys.argv[1]), frames)
