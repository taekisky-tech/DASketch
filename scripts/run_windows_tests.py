# SPDX-License-Identifier: GPL-3.0-or-later
"""Run pytest with the application's normal Windows Qt shutdown path."""

import os
from pathlib import Path
import sys

import pytest


class WindowsSessionExit:
    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_sessionfinish(self, session, exitstatus):
        result = yield
        # Run after terminal reporting, while the session still owns its Qt objects.
        from main import _terminate_windows_process

        sys.stdout.flush()
        sys.stderr.flush()
        _terminate_windows_process(int(session.exitstatus))
        return result


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    plugins = [WindowsSessionExit()] if sys.platform == "win32" else []
    result = int(pytest.main(sys.argv[1:], plugins=plugins))
    raise SystemExit(result)
