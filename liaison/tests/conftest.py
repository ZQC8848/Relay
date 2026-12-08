import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def demo(tmp_path_factory) -> Path:
    """The demo team's repository and session stores, built once per test run."""
    out = tmp_path_factory.mktemp("demo")
    subprocess.run([sys.executable, str(ROOT / "tools/demo/build_demo.py"), "--out", str(out)], check=True, capture_output=True)
    return out


@pytest.fixture(scope="session")
def manifest(demo: Path) -> dict:
    return json.loads((demo / "manifest.json").read_text())


@pytest.fixture(scope="session")
def gold() -> list[dict]:
    return json.loads((ROOT / "eval/scenarios/spokesperson_gold.json").read_text())["questions"]
