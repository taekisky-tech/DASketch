# SPDX-License-Identifier: GPL-3.0-or-later
"""Run pytest with the application's normal Windows Qt shutdown path."""

import os
from pathlib import Path
import sys

import pytest


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = int(pytest.main(sys.argv[1:]))
    if sys.platform == "win32":
        from main import _exit_now
        _exit_now(result)
    raise SystemExit(result)
