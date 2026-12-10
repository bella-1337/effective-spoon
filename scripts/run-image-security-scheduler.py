#!/usr/bin/env python3
"""Moved: run `./scripts/maintenance.py security run-scheduler`.

This path forwards there, so installed timers, runbooks, and CI that still
call it keep working.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from commands import forward  # noqa: E402

if __name__ == "__main__":
    forward(Path(__file__).name)
