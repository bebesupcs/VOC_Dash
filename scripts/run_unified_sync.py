# -*- coding: utf-8 -*-
"""
run_unified_sync.py (하위 호환 진입점)
기존 작업 스케줄러/배치 파일 호환 -> scripts/ingest/fast_unified_sync.py 실행
"""

import argparse
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
CORE_DIR = SCRIPTS_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from voc_paths import ensure_utf8_stdout  # noqa: E402
from fast_unified_sync import run_fast_patch  # noqa: E402

ensure_utf8_stdout()


def main():
    parser = argparse.ArgumentParser(description="Unified VOC Sync (delegates to ingest/fast_unified_sync)")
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
