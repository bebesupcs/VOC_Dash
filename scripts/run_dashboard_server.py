# -*- coding: utf-8 -*-
"""
run_dashboard_server.py (진입점)
Docker / start_dashboard.bat 호환 진입점 -> scripts/ops/run_dashboard_server.py 실행
"""

import runpy
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
CORE_DIR = SCRIPTS_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

import voc_paths  # noqa: E402 - registers core/ingest/analytics/ops on sys.path

if __name__ == "__main__":
    runpy.run_path(str(SCRIPTS_DIR / "ops" / "run_dashboard_server.py"), run_name="__main__")
