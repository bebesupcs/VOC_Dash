# -*- coding: utf-8 -*-
"""
fast_unified_sync.py (진입점)
배치/스케줄러 호환 진입점 -> scripts/ingest/fast_unified_sync.py 실행
"""

import runpy
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
CORE_DIR = SCRIPTS_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

import voc_paths  # noqa: E402 - registers core/ingest/analytics/ops on sys.path
from fast_unified_sync import run_fast_patch  # noqa: E402, F401

if __name__ == "__main__":
    runpy.run_path(str(SCRIPTS_DIR / "ingest" / "fast_unified_sync.py"), run_name="__main__")
