import shutil
import subprocess
from pathlib import Path

import pytest


def test_smith_active_and_passive_marker_behavior():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for the frontend JavaScript regression")
    subprocess.run([node, str(Path(__file__).with_name("test_smith.js"))], check=True)
