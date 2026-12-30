# -*- coding: utf-8 -*-
"""
voc_settings.py
베베숲 VOC 시스템 통합 운영 설정 로더 (`config/voc_settings.json`)

- 운영주차 시작 요일(수~화 등), 일일 마감 시각(17:00), 업무시간(10~17시)
- 주간 브리핑 자동 메일 발송 요일/시각/수신자
- 채널톡 mediumName/mediumId 기반 게시판 자동 카운팅 매핑 및 적용 시작일
"""

import json
from datetime import time as dt_time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SETTINGS_PATH = PROJECT_ROOT / "config" / "voc_settings.json"

KR_SHORT_DAYS = ["월", "화", "수", "목", "금", "토", "일"]
KR_FULL_DAYS = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]

DEFAULT_SETTINGS = {
    "operational_week": {
        "start_weekday": 2,
        "cutoff_hour": 17,
        "cutoff_minute": 0,
        "work_start_hour": 10,
        "work_end_hour": 17,
    },
    "weekly_briefing": {
        "enabled": True,
        "to_email": "cx@bebesup.co.kr",
        "send_weekday": 2,
        "send_hour": 16,
        "send_minute": 0,
    },
    "board_auto_counting": {
        "enabled": True,
        "start_date": "2026-12-23",
        "medium_name_to_mall": {
            "appSmartStore": "네이버(+마마)",
            "appKakaoStore": "카카오",
            "appGs": "GS이숍",
            "appElevenst": "11번가",
            "appShinsegae": "SSG",
            "oliveyoung": "올리브영",
        },
        "medium_id_to_name": {
            "69dc832eaa582f4befdd": "appSmartStore",
            "6afbea6a8a2998e477ef": "appKakaoStore",
            "6afe8fa32efcd6735baa": "appGs",
            "6afc1c6cb033bcde0fcc": "appElevenst",
            "6b0f72c782da84ebdd91": "appShinsegae",
            "6ab9c99a98443dfa9ca9": "oliveyoung",
        },
    },
}


def load_voc_settings():
    """config/voc_settings.json을 실시간으로 읽어 기본값과 병합해 반환"""
    cfg = json.loads(json.dumps(DEFAULT_SETTINGS))
    if SETTINGS_PATH.exists():
        try:
            loaded = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            for section in ("operational_week", "weekly_briefing", "board_auto_counting"):
                if isinstance(loaded.get(section), dict):
                    cfg[section].update(loaded[section])
        except Exception:
            pass
    return cfg


def get_week_start_weekday():
    """운영주차 시작 요일 (Python weekday: 0=월, 1=화, 2=수, 3=목...)"""
    return int(load_voc_settings()["operational_week"].get("start_weekday", 2)) % 7


def get_week_end_weekday():
    return (get_week_start_weekday() + 6) % 7


def get_week_day_labels():
    """(시작요일 한 글자, 종료요일 한 글자) 예: ('수', '화')"""
    sw = get_week_start_weekday()
    return KR_SHORT_DAYS[sw], KR_SHORT_DAYS[(sw + 6) % 7]


def get_dow_names():
    """운영주차 시작 요일부터 7일간 요일 이름 리스트"""
    sw = get_week_start_weekday()
    return [KR_FULL_DAYS[(sw + i) % 7] for i in range(7)]


def get_cutoff_time():
    op = load_voc_settings()["operational_week"]
    return dt_time(int(op.get("cutoff_hour", 17)), int(op.get("cutoff_minute", 0)), 0)


def get_sqlite_week_start_offset():
    """SQLite STRFTIME('%w') (일=0..토=6) 기준 week_start_date 계산용 오프셋"""
    sw = get_week_start_weekday()
    return (6 - sw) % 7


def get_sqlite_anchor_offset():
    """운영주차 7일 중 평일(월~금) 5일의 정중앙(3번째 평일)까지의 오프셋(일수)"""
    sw = get_week_start_weekday()
    weekdays_offsets = [i for i in range(7) if (sw + i) % 7 < 5]
    return weekdays_offsets[2] if len(weekdays_offsets) >= 3 else 2


def get_briefing_schedule():
    wb = load_voc_settings()["weekly_briefing"]
    return {
        "enabled": bool(wb.get("enabled", True)),
        "to_email": str(wb.get("to_email", "cx@bebesup.co.kr")).strip(),
        "send_weekday": int(wb.get("send_weekday", 2)) % 7,
        "send_hour": int(wb.get("send_hour", 16)),
        "send_minute": int(wb.get("send_minute", 0)),
    }


def get_board_auto_config():
    ba = load_voc_settings()["board_auto_counting"]
    name_to_mall = {str(k).strip().lower(): str(v).strip() for k, v in (ba.get("medium_name_to_mall") or {}).items()}
    id_to_name = {str(k).strip(): str(v).strip() for k, v in (ba.get("medium_id_to_name") or {}).items()}
    return {
        "enabled": bool(ba.get("enabled", True)),
        "start_date": str(ba.get("start_date", "2026-12-23")).strip(),
        "medium_name_to_mall_lower": name_to_mall,
        "medium_name_to_mall": ba.get("medium_name_to_mall") or {},
        "medium_id_to_name": id_to_name,
    }


def resolve_medium_name(medium_type, medium_id, raw_medium_name=""):
    """채널톡 API의 mediumId를 실제 쇼핑몰 mediumName(appSmartStore 등)으로 변환"""
    ba = get_board_auto_config()
    mid = str(medium_id or "").strip()
    if mid and mid in ba["medium_id_to_name"]:
        return ba["medium_id_to_name"][mid]
    raw = str(raw_medium_name or "").strip()
    if raw and raw.lower() != "app":
        return raw
    return str(medium_type or "").strip()
