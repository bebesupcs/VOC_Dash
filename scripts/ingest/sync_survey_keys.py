# -*- coding: utf-8 -*-
"""
sync_survey_keys.py
채널톡 고객 프로필(profile.survey_key)에 개인정보 없는 8자리 결정적 난수키를 자동 부여하고,
Tally 설문 응답(uid)을 채널톡 userId / userchat.id와 100% 역매칭하는 모듈.

- 난수키 생성 규칙: sha256("bebesup_csat_v1:" + userId)[:8] (예: a9f3c2e1)
- 개인정보(전화번호·이름) 노출 0%
- 채널톡 워크플로우 [다른 서비스로 메시지 보내기] 웹훅 + 정기 일괄 백필 양쪽 모두 지원
"""

import csv
import hashlib
import io
import json
import os
import sqlite3
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import requests

API_BASE_URL = "https://api.channel.io/open/v5"
SURVEY_KEY_SALT = "bebesup_csat_v1:"
TALLY_FORM_BASE_URL = "https://tally.so/r/M1AWeX?uid="
SURVEY_SENT_TAG = "설문발송완료"
TALLY_SHEET_CSV_URL = "https://docs.google.com/spreadsheets/d/1cktadhpuKUt_biWr1uUVpx0hAoInBHSMW8URhKAGfpc/export?format=csv&gid=1329801918"
CSAT_TEAMCHAT_GROUP_ID = "477159"


def _get_tag_log_path() -> Path:
    for d in [
        Path("/data/db"),
        Path(r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db"),
        Path(r"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db"),
        Path(__file__).resolve().parent.parent.parent / "data",
    ]:
        if d.exists():
            return d / "survey_sent_tag_log.json"
    p = Path(__file__).resolve().parent.parent.parent / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p / "survey_sent_tag_log.json"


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
    hdr = headers or _get_api_headers()
    url = f"{API_BASE_URL}/users/{uid}"
    body = {"profile": {"survey_key": key}}
    r = requests.patch(url, headers=hdr, json=body, timeout=10)
    if r.status_code in (200, 201):
        return {"ok": True, "userId": uid, "survey_key": key}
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


def poll_open_chats_and_assign_keys(limit: int = 50, headers: dict = None, state: str = "opened") -> dict:
    """
    진행 중(opened) 또는 보류 중(snoozed) 상담 고객을 조회해 profile.survey_key가
    8자리 난수키가 아닌 고객에게만 자동 부여 (Webhook/HTTPS 불필요).
    """
    hdr = headers or _get_api_headers()
    url = f"{API_BASE_URL}/user-chats?state={state}&limit={limit}"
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
        cur_sk = str(prof.get("survey_key") or "").strip()
        if len(cur_sk) == 8 and cur_sk.isalnum():
            continue
        res = assign_survey_key_to_user(uid, headers=hdr)
        if res.get("ok"):
            updated += 1
    return {"ok": True, "state": state, "checked": len(users), "updated": updated}


def _label_channel(med_raw: str, tags_list=None) -> str:
    m = str(med_raw or "").lower()
    if "phone" in m or "meet" in m or "call" in m:
        return "전화"
    if "naver" in m:
        return "네이버톡톡"
    if "kakao" in m:
        return "카카오톡"
    if m in ("native", "desk", "web", "app", ""):
        tags_s = ",".join(tags_list or [])
        if "전화" in tags_s or "Call-Chat" in tags_s:
            return "전화"
        return "채팅"
    return med_raw


def lookup_survey_key(uid_key: str, db_path: str = None) -> dict:
    """
    8자리 난수키(uid) -> 채널톡 실시간 API(최근 종료 최대 200건 + 진행/보류) + 로컬 DB 폴백으로
    채널 / 담당자 / 상담 태그 / 상담 원문 링크를 즉시 반환.
    """
    key = str(uid_key or "").strip().lower()
    if not key:
        return {"ok": False, "error": "empty uid"}

    # 1) 채널톡 Open API 실시간 조회 (closed 최대 4페이지=200건, opened/snoozed 각 50건)
    # 주의: API 기본 정렬이 createdAt DESC이므로, 동일 고객의 매칭 상담을 모두 모아 closedAt(종료시각) 최신순으로 선택!
    try:
        hdr = _get_api_headers()
        candidates = []
        for state, max_pages in (("closed", 4), ("opened", 1), ("snoozed", 1)):
            next_cursor = None
            for _ in range(max_pages):
                url = f"{API_BASE_URL}/user-chats?state={state}&limit=50"
                if next_cursor:
                    url += f"&since={next_cursor}"
                r = requests.get(url, headers=hdr, timeout=10)
                if r.status_code != 200:
                    break
                data = r.json()
                mgr_map = {str(m.get("id")): (m.get("name") or "") for m in (data.get("managers") or [])}
                for uc in (data.get("userChats") or []):
                    u_id = str(uc.get("userId") or "").strip()
                    if u_id and make_survey_key(u_id) == key:
                        cid = str(uc.get("id") or "")
                        aid = str(uc.get("assigneeId") or "")
                        tags = uc.get("tags") or []
                        med = (
                            uc.get("contactMediumType")
                            or ((uc.get("source") or {}).get("appMessenger") or {}).get("mediumType")
                            or uc.get("mediumName")
                            or uc.get("mediumType")
                            or ""
                        )
                        sort_ts = int(uc.get("closedAt") or uc.get("updatedAt") or uc.get("createdAt") or 0)
                        candidates.append(
                            (
                                1 if state == "closed" else 0,
                                sort_ts,
                                {
                                    "ok": True,
                                    "uid": key,
                                    "chat_id": cid,
                                    "channel": _label_channel(med, tags),
                                    "manager": mgr_map.get(aid, aid),
                                    "tags": ", ".join(tags),
                                    "url": f"https://channel.works/bebesup/user-chats/{cid}" if cid else "",
                                },
                            )
                        )
                next_cursor = data.get("next")
                if not next_cursor:
                    break
            if candidates and state == "closed":
                break
        if candidates:
            candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
            return candidates[0][2]
    except Exception:
        pass

    # 2) 로컬 SQLite DB 폴백 (과거 상담 매칭)
    cand_dbs = [
        db_path,
        "/data/db/channeltalk_voc.db",
        r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db",
        r"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db",
        r"C:\Users\hshwa\AppData\Local\Temp\channeltalk_voc_local.db",
    ]
    for p in cand_dbs:
        if not p or not os.path.exists(p):
            continue
        try:
            conn = sqlite3.connect(p)
            cur = conn.cursor()
            cur.execute(
                """
                SELECT u.id, u.userId, u.tags, u.mediumName, COALESCE(m.name, u.assigneeId, '')
                FROM userchat u
                LEFT JOIN manager m ON u.assigneeId = m.id
                WHERE u.userId IS NOT NULL AND u.managedAt >= '2025-01-01'
                ORDER BY u.managedAt DESC
                """
            )
            for cid, u_id, tags_s, med, mgr in cur.fetchall():
                if u_id and make_survey_key(u_id) == key:
                    conn.close()
                    tags_list = [t.strip() for t in str(tags_s or "").split(",") if t.strip()]
                    return {
                        "ok": True,
                        "uid": key,
                        "chat_id": cid,
                        "channel": _label_channel(med, tags_list),
                        "manager": mgr or "",
                        "tags": str(tags_s or ""),
                        "url": f"https://channel.works/bebesup/user-chats/{cid}" if cid else "",
                    }
            conn.close()
        except Exception:
            continue

    return {"ok": False, "uid": key, "error": "not_found"}


def track_and_expire_survey_sent_tags(expire_days: int = 30, limit: int = 50, headers: dict = None) -> dict:
    """
    1) 최근 종료된 상담 고객 중 '설문발송완료' 태그가 붙은 고객의 부여 일자를 영구 JSON에 기록
    2) 부여일로부터 expire_days(기본 30일) 경과한 고객은 채널톡 Open API로 '설문발송완료' 태그 자동 제거
    """
    hdr = headers or _get_api_headers()
    log_path = _get_tag_log_path()
    try:
        tag_log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}
        if not isinstance(tag_log, dict):
            tag_log = {}
    except Exception:
        tag_log = {}

    today = datetime.now().date()
    today_str = today.strftime("%Y-%m-%d")
    changed = False
    newly_tracked = 0
    expired_removed = 0

    # 1) 최근 종료 상담에서 '설문발송완료' 보유 고객 감지 및 기록
    try:
        r = requests.get(f"{API_BASE_URL}/user-chats?state=closed&limit={limit}", headers=hdr, timeout=10)
        if r.status_code == 200:
            for u in (r.json().get("users") or []):
                uid = str(u.get("id") or "").strip()
                if not uid:
                    continue
                tags = u.get("tags") or []
                if SURVEY_SENT_TAG in tags:
                    if uid not in tag_log:
                        tag_log[uid] = today_str
                        newly_tracked += 1
                        changed = True
                elif uid in tag_log:
                    del tag_log[uid]
                    changed = True
    except Exception:
        pass

    # 2) expire_days(30일) 경과 고객 태그 자동 삭제
    for uid, sent_str in list(tag_log.items()):
        try:
            sent_dt = datetime.strptime(str(sent_str)[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        if (today - sent_dt).days < expire_days:
            continue
        try:
            gu = requests.get(f"{API_BASE_URL}/users/{uid}", headers=hdr, timeout=10)
            if gu.status_code == 404:
                del tag_log[uid]
                changed = True
                continue
            if gu.status_code != 200:
                continue
            cur_tags = (gu.json().get("user") or {}).get("tags") or []
            if SURVEY_SENT_TAG not in cur_tags:
                del tag_log[uid]
                changed = True
                continue
            new_tags = [t for t in cur_tags if t != SURVEY_SENT_TAG]
            pu = requests.patch(f"{API_BASE_URL}/users/{uid}", headers=hdr, json={"tags": new_tags}, timeout=10)
            if pu.status_code in (200, 201):
                del tag_log[uid]
                expired_removed += 1
                changed = True
        except Exception:
            continue

    if changed:
        try:
            log_path.write_text(json.dumps(tag_log, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return {
        "ok": True,
        "tracked_total": len(tag_log),
        "newly_tracked": newly_tracked,
        "expired_removed": expired_removed,
        "log_path": str(log_path),
    }


def _get_notified_log_path() -> Path:
    return _get_tag_log_path().parent / "tally_notified_ids.json"


def send_teamchat_message(group_id: str, text: str, bot_name: str = "베베숲", headers: dict = None, button_url: str = "", button_title: str = "🔗 상담 원문 바로가기") -> dict:
    """채널톡 팀챗 그룹(예: 만족도조사 477159)에 클릭 가능한 링크/버튼 포함 봇 메시지 발송"""
    hdr = headers or _get_api_headers()
    url = f"{API_BASE_URL}/groups/{group_id}/messages"
    params = {"botName": bot_name} if bot_name else {}
    body = {"blocks": [{"type": "text", "value": text}]}
    if button_url:
        body["buttons"] = [{"title": button_title, "colorVariant": "cobalt", "url": button_url}]
    r = requests.post(url, headers=hdr, params=params, json=body, timeout=10)
    if r.status_code in (200, 201):
        return {"ok": True}
    # buttons 스키마 오류 시 텍스트+link 태그만으로 폴백
    if button_url:
        r2 = requests.post(url, headers=hdr, params=params, json={"blocks": [{"type": "text", "value": text}]}, timeout=10)
        if r2.status_code in (200, 201):
            return {"ok": True}
    return {"ok": False, "status": r.status_code, "error": r.text[:200]}


def poll_tally_sheet_and_notify_teamchat(group_id: str = CSAT_TEAMCHAT_GROUP_ID, headers: dict = None) -> dict:
    """
    구글 시트 'Tally응답' 탭의 신규 응답을 감지해 채널톡 '만족도조사' 팀챗으로
    점수·채널·담당자·의견·상담 원문 링크를 자동 알림 발송.
    """
    hdr = headers or _get_api_headers()
    log_path = _get_notified_log_path()
    try:
        notified = set(json.loads(log_path.read_text(encoding="utf-8"))) if log_path.exists() else set()
    except Exception:
        notified = set()

    try:
        req = urllib.request.Request(TALLY_SHEET_CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode("utf-8", errors="ignore")
        rows = list(csv.reader(io.StringIO(raw)))
    except Exception as e:
        return {"ok": False, "error": str(e), "sent": 0}

    if len(rows) < 2:
        return {"ok": True, "checked": 0, "sent": 0}

    header = [c.strip() for c in rows[0]]
    idx_id = next((i for i, h in enumerate(header) if "submission" in h.lower()), 0)
    idx_uid = next((i for i, h in enumerate(header) if h.lower() == "uid"), 4)
    idx_score = next((i for i, h in enumerate(header) if "만족" in h or "rating" in h.lower()), 5)
    idx_bad = next((i for i, h in enumerate(header) if "아쉬" in h), 6)
    idx_cmt = next((i for i, h in enumerate(header) if "의견" in h or "칭찬" in h), 7)

    sent = 0
    changed = False
    for r in rows[1:]:
        if len(r) <= idx_score:
            continue
        sub_id = str(r[idx_id] or "").strip()
        score_s = str(r[idx_score] or "").strip()
        if not sub_id or not score_s or sub_id in notified:
            continue
        uid = str(r[idx_uid] or "").strip() if idx_uid < len(r) else ""
        bad = str(r[idx_bad] or "").strip() if idx_bad < len(r) else ""
        cmt = str(r[idx_cmt] or "").strip() if idx_cmt < len(r) else ""

        try:
            sc_num = float(score_s)
        except Exception:
            sc_num = 0.0

        info = lookup_survey_key(uid) if uid else {}
        ch = info.get("channel") or "외부설문"
        mgr = info.get("manager") or "미배정"
        tags = info.get("tags") or ""
        chat_url = info.get("url") or ""

        if sc_num <= 3:
            head = f"🚨 [불만족 · {int(sc_num)}점] ({ch} / {mgr})"
        else:
            head = f"😊 [만족 · {int(sc_num)}점] ({ch} / {mgr})"

        lines = [head]
        if bad:
            lines.append(f"• 아쉬운 점: {bad}")
        if cmt:
            lines.append(f"• 고객 의견: {cmt}")
        if tags:
            lines.append(f"• 상담 태그: {tags}")
        if chat_url:
            lines.append(f'<link type="url" value="{chat_url}">{chat_url}</link>')

        res = send_teamchat_message(group_id, "\n".join(lines), bot_name="베베숲", headers=hdr, button_url=chat_url)
        if res.get("ok"):
            notified.add(sub_id)
            sent += 1
            changed = True

    if changed:
        try:
            log_path.write_text(json.dumps(sorted(notified), ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    return {"ok": True, "checked": len(rows) - 1, "sent": sent}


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
