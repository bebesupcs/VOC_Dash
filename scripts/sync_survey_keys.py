# -*- coding: utf-8 -*-
"""
sync_survey_keys.py
채널톡 고객 프로필(profile.survey_key)에 개인정보 없는 8자리 결정적 난수키를 자동 부여하고,
Tally 설문 응답(uid)을 채널톡 userId / userchat.id와 100% 역매칭하는 모듈.

- 난수키 생성 규칙: sha256("bebesup_csat_v1:" + userId)[:8] (예: a9f3c2e1)
- 개인정보(전화번호·이름) 노출 0%
- 채널톡 워크플로우 [다른 서비스로 메시지 보내기] 웹훅 + 정기 일괄 백필 양쪽 모두 지원
"""

import hashlib
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

API_BASE_URL = "https://api.channel.io/open/v5"
SURVEY_KEY_SALT = "bebesup_csat_v1:"
TALLY_FORM_BASE_URL = "https://tally.so/r/M1AWeX?uid="


def make_survey_key(user_id: str) -> str:
    """userId -> 개인정보 없는 8자리 결정적 난수 코드"""
    uid = str(user_id or "").strip()
    if not uid:
        return ""
    return hashlib.sha256(f"{SURVEY_KEY_SALT}{uid}".encode("utf-8")).hexdigest()[:8]


def _get_api_headers():
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import sync_channeltalk_api as sca

    cfg = sca.load_config()
    ak = cfg.get("access_key") or os.environ.get("CHANNEL_ACCESS_KEY", "")
    sec = cfg.get("access_secret") or os.environ.get("CHANNEL_ACCESS_SECRET", "")
    if not ak or not sec:
        raise RuntimeError("ChannelTalk Open API 키(access_key/access_secret)가 설정되지 않았습니다.")
    return {
        "x-access-key": ak,
        "x-access-secret": sec,
        "Content-Type": "application/json",
    }


def extract_user_id_from_webhook(payload: dict) -> str:
    """채널톡 웹훅 JSON에서 userId 자동 추출"""
    if not isinstance(payload, dict):
        return ""
    # 1) 직접 키
    for k in ("userId", "user_id"):
        if payload.get(k):
            return str(payload[k]).strip()
    # 2) entity.userId (UserChat 이벤트) 또는 entity.id (User 이벤트)
    ent = payload.get("entity")
    if isinstance(ent, dict):
        if ent.get("userId"):
            return str(ent["userId"]).strip()
        if payload.get("type") == "user" and ent.get("id"):
            return str(ent["id"]).strip()
    # 3) refers.user.id
    refers = payload.get("refers")
    if isinstance(refers, dict):
        u = refers.get("user")
        if isinstance(u, dict) and u.get("id"):
            return str(u["id"]).strip()
        uc = refers.get("userChat")
        if isinstance(uc, dict) and uc.get("userId"):
            return str(uc["userId"]).strip()
    # 4) user.id
    u = payload.get("user")
    if isinstance(u, dict) and u.get("id"):
        return str(u["id"]).strip()
    return ""


def assign_survey_key_to_user(user_id: str, headers: dict = None) -> dict:
    """채널톡 Open API로 고객 profile.survey_key에 8자리 난수키 즉시 기록"""
    uid = str(user_id or "").strip()
    if not uid:
        return {"ok": False, "error": "empty user_id"}

    key = make_survey_key(uid)
    full_url = f"{TALLY_FORM_BASE_URL}{key}"
    hdr = headers or _get_api_headers()
    url = f"{API_BASE_URL}/users/{uid}"
    body = {"profile": {"survey_key": full_url}}
    r = requests.patch(url, headers=hdr, json=body, timeout=10)
    if r.status_code in (200, 201):
        return {"ok": True, "userId": uid, "survey_key": full_url}
    return {"ok": False, "userId": uid, "status": r.status_code, "error": r.text[:200]}


def backfill_recent_users(db_path: str, days: int = 30, limit: int = 500, dry_run: bool = False):
    """최근 N일간 인입된 고유 userId에 profile.survey_key 일괄 부여"""
    since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        SELECT DISTINCT userId
        FROM userchat
        WHERE managedAt >= ? AND userId IS NOT NULL AND TRIM(userId) != ''
        ORDER BY managedAt DESC
        LIMIT ?
        """,
        (since, limit),
    )
    user_ids = [r[0] for r in cur.fetchall()]
    conn.close()

    print(f"[survey_key 백필] 최근 {days}일 고유 고객 {len(user_ids)}명 대상 (dry_run={dry_run})")
    if dry_run:
        for uid in user_ids[:5]:
            print(f"  sample: {uid} -> {make_survey_key(uid)}")
        return {"total": len(user_ids), "updated": 0, "failed": 0}

    hdr = _get_api_headers()
    ok_cnt = 0
    fail_cnt = 0
    for i, uid in enumerate(user_ids, 1):
        res = assign_survey_key_to_user(uid, headers=hdr)
        if res.get("ok"):
            ok_cnt += 1
        else:
            fail_cnt += 1
            if fail_cnt <= 5:
                print(f"  ⚠️ 실패 ({uid}): {res.get('status')} {res.get('error')}")
        if i % 20 == 0:
            time.sleep(0.2)
    print(f"[survey_key 백필 완료] 성공: {ok_cnt}명 / 실패: {fail_cnt}명")
    return {"total": len(user_ids), "updated": ok_cnt, "failed": fail_cnt}


def poll_open_chats_and_assign_keys(limit: int = 50, headers: dict = None) -> dict:
    """
    진행 중(opened) 상담 고객을 조회해 profile.survey_key가 비어있는 고객에게만
    8자리 익명 난수키를 자동 부여 (Webhook/HTTPS 불필요).
    """
    hdr = headers or _get_api_headers()
    url = f"{API_BASE_URL}/user-chats?state=opened&limit={limit}"
    r = requests.get(url, headers=hdr, timeout=10)
    if r.status_code != 200:
        return {"ok": False, "status": r.status_code, "updated": 0}
    data = r.json()
    users = data.get("users") or []
    updated = 0
    for u in users:
        uid = str(u.get("id") or "").strip()
        if not uid:
            continue
        prof = u.get("profile") or {}
        if str(prof.get("survey_key") or "").startswith(TALLY_FORM_BASE_URL):
            continue
        res = assign_survey_key_to_user(uid, headers=hdr)
        if res.get("ok"):
            updated += 1
    return {"ok": True, "checked": len(users), "updated": updated}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Assign deterministic 8-char survey_key to ChannelTalk users")
    parser.add_argument("--user-id", default="", help="Single userId to test/assign")
    parser.add_argument("--backfill-days", type=int, default=0, help="Backfill users from recent N days")
    parser.add_argument("--db", default=r"C:\Users\hshwa\AppData\Local\Temp\channeltalk_voc_local.db")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.user_id:
        print(assign_survey_key_to_user(args.user_id))
    elif args.backfill_days > 0:
        backfill_recent_users(args.db, days=args.backfill_days, dry_run=args.dry_run)
    else:
        print("Usage: --user-id <UID> or --backfill-days 30 [--dry-run]")
