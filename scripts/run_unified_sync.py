# -*- coding: utf-8 -*-
"""
run_unified_sync.py
하위 호환용 래퍼 스크립트 (기존 작업 스케줄러 / 배치 파일 호환 유지)

실제 동기화 로직은 fast_unified_sync.py로 단일화되었습니다.
"""

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from fast_unified_sync import run_fast_patch
from voc_paths import ensure_utf8_stdout

ensure_utf8_stdout()


def main():
    parser = argparse.ArgumentParser(description="Unified VOC Sync (delegates to fast_unified_sync)")
    parser.add_argument("--force", action="store_true", help="Force re-export dashboard data")
    parser.add_argument("--days", type=int, default=7, help="ChannelTalk API sync days back")
    parser.add_argument("--no-api", action="store_true", help="Skip ChannelTalk API sync")
    args = parser.parse_args()

    result = run_fast_patch(
        force_export=args.force,
        sync_api=not args.no_api,
        api_days=args.days,
    )
    sys.exit(0 if result.get("success") else 1)


if __name__ == "__main__":
    main()
