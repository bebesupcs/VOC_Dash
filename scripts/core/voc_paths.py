# -*- coding: utf-8 -*-
r"""
voc_paths.py
베베숲 VOC 대시보드 공통 경로 해석 및 콘솔 초기화 유틸리티 (Single Source of Truth)

Docker(/data), Synology NAS(/volume1/...), Windows(X:\...) 환경에서
동일한 기준 경로와 SQLite DB 경로를 일관되게 제공합니다.
"""

import sys
from pathlib import Path

# scripts/core/voc_paths.py -> parent(core) -> parent(scripts) -> parent(project root)
SCRIPTS_DIR = Path(__file__).resolve().parent.parent
BASE_DIR = SCRIPTS_DIR.parent
DASHBOARD_DIR = BASE_DIR / "dashboard"
LOGS_DIR = BASE_DIR / "logs"
CONFIG_DIR = BASE_DIR / "config"
TEMPLATES_DIR = BASE_DIR / "templates"

CATEGORY_DIRS = [
    SCRIPTS_DIR,
    SCRIPTS_DIR / "core",
    SCRIPTS_DIR / "ingest",
    SCRIPTS_DIR / "analytics",
    SCRIPTS_DIR / "ops",
]

CANDIDATE_BASES = [
    Path("/data"),
    Path("/volume1/data/11. VOC, CCM 자료 등/1. VOC 불만접수현황"),
    Path("/volume1/DATA/11. VOC, CCM 자료 등/1. VOC 불만접수현황"),
    Path(r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황"),
]


def ensure_script_paths():
    """scripts/ 및 모든 카테고리 하위 폴더를 sys.path에 등록합니다."""
    for d in CATEGORY_DIRS:
        s = str(d)
        if s not in sys.path:
            sys.path.insert(0, s)


def ensure_utf8_stdout():
    """Windows 콘솔 등에서 UTF-8 출력을 보장합니다."""
    if getattr(sys.stdout, "encoding", None) != "utf-8":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass


def get_x_base() -> Path:
    """현재 실행 환경에 존재하는 VOC 데이터 루트 경로를 반환합니다."""
    return next((p for p in CANDIDATE_BASES if p.exists()), CANDIDATE_BASES[-1])


def get_default_db_path() -> Path:
    """현재 실행 환경에 맞는 메인 SQLite DB 경로를 반환합니다."""
    for base in CANDIDATE_BASES:
        db = base / "db" / "channeltalk_voc.db"
        if db.exists():
            return db
    return get_x_base() / "db" / "channeltalk_voc.db"


ensure_script_paths()
X_BASE = get_x_base()
DB_PATH = get_default_db_path()
