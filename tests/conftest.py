import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("GURT_DATA", str(tmp_path / "data"))
    from gurt_engine.scene import StatsOnly
    from gurt_engine.server import Engine
    events = []
    e = Engine(events.append, StatsOnly())
    e.events = events
    return e


@pytest.fixture(scope="session")
def clips():
    return sorted((ROOT / "data").glob("*_ilog_sample.mp4"))


def make(path, *args):
    import subprocess
    from gurt_engine.video import find_ffmpeg
    subprocess.run([find_ffmpeg(), "-v", "error", "-y", *args, str(path)], check=True)
    return path
