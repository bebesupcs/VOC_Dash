# -*- coding: utf-8 -*-
"""
kpi_2027_analytics.py
베베숲 CX팀 5대 KPI 종합 현황판 데이터 산출 엔진 (주간/월간/분기/연간 필터 100% 연동)

산출 항목:
  1. 상담 후 고객만족도 CSAT (가중치 30%) — DB profile_csat
  2. 24시간 내 최초 유효 답변율 (가중치 20%) — 채널톡 원본 InOperation + snoozedAt + 확인약속 미발신 차감 (안 A/B 토글)
  3. 동일 사유 7일 내 실질 재인입율 (가중치 20%) — RECONTACT_ANALYTICS 연동
  4. 품질 이슈 후속 조치·효과 검증률 (가중치 20%) — 추후 정의 예정
  5. AI 상담 운영 분석 및 콘텐츠 개선 관리 (가중치 10%) — ALF 자체 처리율 + alfCxScore + 이관 TOP 태그
"""

import glob
import hashlib
import io
import os
import re
import sqlite3
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta

CSAT_SHEET_ID = "1cktadhpuKUt_biWr1uUVpx0hAoInBHSMW8URhKAGfpc"
CSAT_SHEET_XLSX_URL = f"https://docs.google.com/spreadsheets/d/{CSAT_SHEET_ID}/export?format=xlsx"
SURVEY_KEY_SALT = "bebesup_csat_v1:"


def _make_survey_key(user_id):
    uid = str(user_id or "").strip()
    if not uid:
        return ""
    return hashlib.sha256(f"{SURVEY_KEY_SALT}{uid}".encode("utf-8")).hexdigest()[:8]

try:
    import openpyxl
except ImportError:
    openpyxl = None


def _find_data_roots():
    candidates = [
        "/data",
        "/volume1/data/11. VOC, CCM 자료 등/1. VOC 불만접수현황",
        "/volume1/DATA/11. VOC, CCM 자료 등/1. VOC 불만접수현황",
        r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황",
        r"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황",
    ]
    return [p for p in candidates if os.path.isdir(p)]


def _to_float(v):
    if v is None or v == "":
        return None
    try:
        return float(v)
    except Exception:
        return None


def _parse_hms_str(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    try:
        return float(s)
    except Exception:
        pass
    d = re.search(r"(\d+)\s*d", s)
    h = re.search(r"(\d+)\s*h", s)
    m = re.search(r"(\d+)\s*m", s)
    sec = re.search(r"(\d+)\s*s", s)
    if any([d, h, m, sec]):
        return (
            (int(d.group(1)) * 86400 if d else 0)
            + (int(h.group(1)) * 3600 if h else 0)
            + (int(m.group(1)) * 60 if m else 0)
            + (int(sec.group(1)) if sec else 0)
        )
    return None


def _empty_csat():
    return {
        "resp": 0,
        "sat45": 0,
        "score_sum": 0.0,
        "simple_resp": 0,
        "simple_sat45": 0,
        "simple_sum": 0.0,
        "claim_resp": 0,
        "claim_sat45": 0,
        "claim_sum": 0.0,
        "agent_handled": 0,
        "chat_agent": 0,
        "scores": {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0},
    }


def _empty_ai():
    return {
        "ai_inflow": 0,
        "ai_completed": 0,
        "ai_transferred": 0,
        "info_in": 0,
        "info_cmp": 0,
        "chat_in": 0,
        "chat_cmp": 0,
        "naver_in": 0,
        "naver_cmp": 0,
        "cx_eval": 0,
        "cx_pass4": 0,
        "cx_low3": 0,
        "cx_sum": 0.0,
    }


def _empty_valid():
    return {
        "np_tot": 0,
        "np_ok8": 0,
        "np_ok24": 0,
        "np_over24": 0,
        "np_no_ans": 0,
        "np_ok2": 0,
        "np_close8": 0,
        "np_snooze": 0,
        "chat_tot": 0,
        "chat_ok8": 0,
        "naver_tot": 0,
        "naver_ok8": 0,
        "ph_tot": 0,
        "ph_ok8": 0,
        "promise_fail": 0,
    }


def _norm_week_key(yr, wk):
    if not wk:
        return ""
    s = str(wk).strip()
    if re.match(r"^\d{4}-W\d+", s):
        return s
    if re.match(r"^W\d+", s) and yr and len(yr) == 4:
        return f"{yr}-{s}"
    return s


def _fetch_csat_google_sheet():
    """구글 시트([CX팀] 상담만족도조사 -> 만족도 탭 + Tally응답 탭) 실시간 다운로드"""
    if openpyxl is None:
        return []
    try:
        req = urllib.request.Request(CSAT_SHEET_XLSX_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=15).read()
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        out = []

        # 1) 기존 '만족도' 탭
        if "만족도" in wb.sheetnames:
            ws = wb["만족도"]
            for r in ws.iter_rows(min_row=2, values_only=True):
                if not r or (r[0] is None and r[2] is None):
                    continue
                dt_v, mgr, score, cid, reason, fault, yr, mo = (list(r) + [None] * 8)[:8]
                if score is None:
                    continue
                try:
                    sc_val = float(score)
                except Exception:
                    continue
                reason_s = str(reason or "").strip()
                if "테스트" in reason_s or "test" in reason_s.lower():
                    continue
                dt_str = str(dt_v)[:10] if dt_v else ""
                if len(dt_str) < 10 and yr and mo:
                    dt_str = f"{int(yr):04d}-{int(mo):02d}-01"
                ym = dt_str[:7] if len(dt_str) >= 7 else ""
                if not ym or ym < "2025-01":
                    continue
                out.append(
                    {
                        "date": dt_str,
                        "ym": ym,
                        "manager": str(mgr or "").strip(),
                        "score": sc_val,
                        "chat_id": str(cid or "").strip(),
                        "reason": reason_s,
                        "fault": str(fault or "").strip(),
                        "channel": "",
                    }
                )

        # 2) Tally 외부 설문('Tally응답' 탭) 자동 합산
        if "Tally응답" in wb.sheetnames:
            ws_t = wb["Tally응답"]
            it = ws_t.iter_rows(values_only=True)
            try:
                header = [str(c).strip() if c is not None else "" for c in next(it)]
            except StopIteration:
                header = []
            if header:
                idx_sub = next((i for i, h in enumerate(header) if "submitted" in h.lower()), None)
                idx_ch = next((i for i, h in enumerate(header) if h.lower() == "channel"), None)
                idx_uid = next((i for i, h in enumerate(header) if h.lower() == "uid"), None)
                idx_score = next((i for i, h in enumerate(header) if "만족" in h or "rating" in h.lower()), None)
                idx_bad = next((i for i, h in enumerate(header) if "아쉬" in h), None)
                idx_cmt = next((i for i, h in enumerate(header) if "의견" in h or "칭찬" in h), None)
                idx_m_ch = next((i for i, h in enumerate(header) if h == "채널"), None)
                idx_m_mgr = next((i for i, h in enumerate(header) if h == "담당자"), None)
                idx_m_memo = next((i for i, h in enumerate(header) if h == "의견"), None)
                idx_m_fault = next((i for i, h in enumerate(header) if "과실" in h), None)
                idx_m_cause = next((i for i, h in enumerate(header) if "원인" in h), None)
                for r in it:
                    if not r or idx_score is None or idx_score >= len(r) or r[idx_score] is None:
                        continue
                    try:
                        sc_val = float(r[idx_score])
                    except Exception:
                        continue
                    dt_raw = r[idx_sub] if (idx_sub is not None and idx_sub < len(r)) else None
                    # Tally Submitted at(UTC) -> KST(+9h) 보정
                    dt_str = ""
                    if isinstance(dt_raw, datetime):
                        dt_str = (dt_raw + timedelta(hours=9)).strftime("%Y-%m-%d")
                    elif dt_raw:
                        raw_s = str(dt_raw).strip()
                        parsed_dt = None
                        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
                            try:
                                parsed_dt = datetime.strptime(raw_s[:19], fmt)
                                break
                            except Exception:
                                pass
                        dt_str = (parsed_dt + timedelta(hours=9)).strftime("%Y-%m-%d") if parsed_dt else raw_s[:10]
                    ym = dt_str[:7] if len(dt_str) >= 7 else ""
                    if not ym or ym < "2025-01":
                        continue
                    ch_s = str(r[idx_ch] or "").strip() if (idx_ch is not None and idx_ch < len(r)) else ""
                    m_ch_s = str(r[idx_m_ch] or "").strip() if (idx_m_ch is not None and idx_m_ch < len(r)) else ""
                    m_mgr_s = str(r[idx_m_mgr] or "").strip() if (idx_m_mgr is not None and idx_m_mgr < len(r)) else ""
                    eff_ch = m_ch_s or ch_s
                    uid_s = str(r[idx_uid] or "").strip() if (idx_uid is not None and idx_uid < len(r)) else ""
                    bad_s = str(r[idx_bad] or "").strip() if (idx_bad is not None and idx_bad < len(r)) else ""
                    cmt_s = str(r[idx_cmt] or "").strip() if (idx_cmt is not None and idx_cmt < len(r)) else ""
                    memo_s = str(r[idx_m_memo] or "").strip() if (idx_m_memo is not None and idx_m_memo < len(r)) else ""
                    fault_s = str(r[idx_m_fault] or "").strip() if (idx_m_fault is not None and idx_m_fault < len(r)) else ""
                    cause_s = str(r[idx_m_cause] or "").strip() if (idx_m_cause is not None and idx_m_cause < len(r)) else ""
                    prefix_cause = f"[{cause_s}] " if cause_s else ""
                    reason_parts = [p for p in [memo_s, bad_s, cmt_s] if p]
                    reason_s = prefix_cause + " / ".join(reason_parts)
                    if "테스트" in reason_s or "test" in reason_s.lower() or uid_s.lower().startswith("test"):
                        continue
                    out.append(
                        {
                            "date": dt_str,
                            "ym": ym,
                            "manager": m_mgr_s or (f"Tally({eff_ch})" if eff_ch else "Tally"),
                            "score": sc_val,
                            "chat_id": uid_s,
                            "reason": reason_s,
                            "fault": fault_s or "-",
                            "channel": eff_ch or "외부링크",
                        }
                    )

        wb.close()
        return out
    except Exception as e:
        print(f"  ⚠️ CSAT 구글 시트 실시간 동기화 실패(DB 단독 사용): {e}")
        return []


def _norm_phone(s):
    digits = re.sub(r"[^0-9]", "", str(s or ""))
    if digits.startswith("82") and len(digits) >= 10:
        digits = "0" + digits[2:]
    return digits


def _compute_csat_and_ai_from_db(conn):
    cur = conn.cursor()

    # Map chat_id -> metadata, plus userId & phone -> list of (date, chat_id) for Tally auto-matching
    cur.execute(
        """
        SELECT u.id, substr(u.managedAt, 1, 10), substr(u.managedAt, 1, 4), u.week,
               u.tags, u.tag_a, u.mediumName, COALESCE(m.name, u.assigneeId, ''), COALESCE(u.userId, '')
        FROM userchat u
        LEFT JOIN manager m ON u.assigneeId = m.id
        WHERE u.managedAt >= '2025-01-01'
        ORDER BY u.managedAt DESC
        """
    )
    chat_week_map = {}
    chat_meta_map = {}
    user_chats_map = defaultdict(list)
    survey_key_to_uid = {}
    for cid, dt, yr, wk, tags, tag_a, med, mgr, uid_db in cur.fetchall():
        if not cid:
            continue
        wkey = _norm_week_key(yr, wk) if wk else ""
        if wkey:
            chat_week_map[cid] = wkey
        chat_meta_map[cid] = {
            "date": dt or "",
            "week": wkey,
            "tags": tags or "",
            "tag_a": tag_a or "",
            "med": (med or "").lower(),
            "mgr": mgr or "",
        }
        if uid_db:
            user_chats_map[uid_db].append((dt or "", cid))
            survey_key_to_uid[_make_survey_key(uid_db)] = uid_db

    # Phone number -> recent (date, user_chat_id) from standard_meet for phone Tally matching
    phone_chats_map = defaultdict(list)
    try:
        cur.execute(
            """
            SELECT from_number, substr(started_at, 1, 10), user_chat_id
            FROM standard_meet
            WHERE started_at >= '2025-01-01' AND from_number IS NOT NULL AND user_chat_id IS NOT NULL
            ORDER BY started_at DESC
            """
        )
        for ph, dt, ucid in cur.fetchall():
            np_ph = _norm_phone(ph)
            if np_ph and ucid:
                phone_chats_map[np_ph].append((dt or "", ucid))
    except Exception:
        pass

    def _resolve_tally_uid(raw_uid, sub_date):
        if not raw_uid:
            return ""
        # 1) 8자리 난수키(survey_key) -> userId -> 가장 최근 userchat.id
        resolved_uid = survey_key_to_uid.get(raw_uid.lower(), "")
        if resolved_uid and resolved_uid in user_chats_map:
            for dt, cid in user_chats_map[resolved_uid]:
                if not sub_date or dt <= sub_date:
                    return cid
            return user_chats_map[resolved_uid][0][1]
        # 2) 직접 chat_id
        if raw_uid in chat_meta_map:
            return raw_uid
        # 3) 직접 userId
        if raw_uid in user_chats_map:
            for dt, cid in user_chats_map[raw_uid]:
                if not sub_date or dt <= sub_date:
                    return cid
            return user_chats_map[raw_uid][0][1]
        # 4) 폴백: 전화번호
        np_ph = _norm_phone(raw_uid)
        if len(np_ph) >= 9 and np_ph in phone_chats_map:
            for dt, cid in phone_chats_map[np_ph]:
                if not sub_date or dt <= sub_date:
                    return cid
            return phone_chats_map[np_ph][0][1]
        return raw_uid

    # 1. CSAT by month & by week (DB + Google Sheet 자동 병합, chat_id 기준 중복 제거)
    csat_by_month = defaultdict(_empty_csat)
    csat_by_week = defaultdict(_empty_csat)

    cur.execute(
        """
        SELECT substr(managedAt, 1, 7) as ym,
               substr(managedAt, 1, 4) as yr,
               week,
               SUM(CASE
                     WHEN is_agent_handled = 1 THEN 1
                     WHEN substr(managedAt, 1, 4) = '2025'
                          AND LOWER(COALESCE(mediumName, '')) != 'phonenumber'
                          AND assigneeId IS NOT NULL AND TRIM(assigneeId) != ''
                     THEN 1
                     ELSE 0
                   END) as ag_cnt,
               SUM(CASE
                     WHEN (is_agent_handled = 1 OR (substr(managedAt, 1, 4) = '2025' AND assigneeId IS NOT NULL AND TRIM(assigneeId) != ''))
                          AND (mediumName IS NULL OR TRIM(mediumName) = '')
                     THEN 1
                     ELSE 0
                   END) as chat_ag
        FROM userchat
        WHERE managedAt >= '2025-01-01'
        GROUP BY ym, yr, week
        """
    )
    for ym, yr, wk, ag_cnt, chat_ag in cur.fetchall():
        ag = int(ag_cnt or 0)
        ca = int(chat_ag or 0)
        if ym:
            csat_by_month[ym]["agent_handled"] += ag
            csat_by_month[ym]["chat_agent"] += ca
        wkey = _norm_week_key(yr, wk)
        if wkey:
            csat_by_week[wkey]["agent_handled"] += ag
            csat_by_week[wkey]["chat_agent"] += ca

    # Fetch Google Sheet rows first (authoritative for reason/fault/manual additions)
    sheet_rows = _fetch_csat_google_sheet()
    merged_records = []
    seen_cids = set()

    for sr in sheet_rows:
        raw_cid = sr["chat_id"]
        cid = _resolve_tally_uid(raw_cid, sr["date"]) if sr.get("channel") else raw_cid
        if cid:
            if cid in seen_cids:
                continue
            seen_cids.add(cid)
        meta = chat_meta_map.get(cid, {})
        tags_s = meta.get("tags", "")
        if "테스트" in tags_s:
            continue
        resolved_mgr = meta.get("mgr", "") if sr.get("channel") and meta.get("mgr") else (sr["manager"] or meta.get("mgr", ""))
        merged_records.append(
            {
                "chat_id": cid if cid in chat_meta_map else ("" if sr.get("channel") else cid),
                "date": sr["date"],
                "ym": sr["ym"],
                "week": meta.get("week", ""),
                "score": sr["score"],
                "tags": tags_s,
                "tag_a": meta.get("tag_a", ""),
                "med": meta.get("med", "") or ("phonenumber" if sr.get("channel") == "전화" else ("appnavertalk" if sr.get("channel") == "네이버톡톡" else "")),
                "manager": resolved_mgr,
                "reason": sr["reason"],
                "fault": sr["fault"],
                "source": "sheet",
            }
        )

    # Supplement with DB profile_csat rows not yet in Google Sheet
    cur.execute(
        """
        SELECT u.id, substr(u.managedAt, 1, 10) as dt, substr(u.managedAt, 1, 7) as ym,
               substr(u.managedAt, 1, 4) as yr, u.week,
               u.profile_csat, u.tags, u.tag_a, u.mediumName, COALESCE(m.name, u.assigneeId, '') as mgr
        FROM userchat u
        LEFT JOIN manager m ON u.assigneeId = m.id
        WHERE u.managedAt >= '2025-01-01' AND u.profile_csat IS NOT NULL
        ORDER BY u.managedAt DESC
        """
    )
    for cid, dt, ym, yr, wk, score, tags, tag_a, med, mgr in cur.fetchall():
        if not ym or score is None or (cid and cid in seen_cids):
            continue
        tags_s = tags or ""
        if "테스트" in tags_s:
            continue
        if cid:
            seen_cids.add(cid)
        merged_records.append(
            {
                "chat_id": cid or "",
                "date": dt or "",
                "ym": ym,
                "week": _norm_week_key(yr, wk),
                "score": float(score),
                "tags": tags_s,
                "tag_a": tag_a or "",
                "med": (med or "").lower(),
                "manager": mgr or "",
                "reason": "",
                "fault": "-",
                "source": "db",
            }
        )

    merged_records.sort(key=lambda x: x["date"], reverse=True)
    low_items = []
    for rec in merged_records:
        sc = float(rec["score"])
        sc_int = str(max(1, min(5, int(round(sc)))))
        tags_s = rec["tags"]
        is_claim = ("클레임" in tags_s) or ("불만" in tags_s) or ("클레임" in rec["tag_a"])
        wkey = rec["week"]

        targets = [csat_by_month[rec["ym"]]]
        if wkey:
            targets.append(csat_by_week[wkey])
        for d in targets:
            d["resp"] += 1
            d["score_sum"] += sc
            d["scores"][sc_int] += 1
            if sc >= 4.0:
                d["sat45"] += 1
            if is_claim:
                d["claim_resp"] += 1
                d["claim_sum"] += sc
                if sc >= 4.0:
                    d["claim_sat45"] += 1
            else:
                d["simple_resp"] += 1
                d["simple_sum"] += sc
                if sc >= 4.0:
                    d["simple_sat45"] += 1

        if sc <= 3.0 and len(low_items) < 50:
            ch = "전화" if rec["med"] == "phonenumber" else ("네이버톡톡" if rec["med"] == "appnavertalk" else "채팅")
            low_items.append(
                {
                    "date": rec["date"],
                    "ym": rec["ym"],
                    "week": wkey,
                    "chat_id": rec["chat_id"],
                    "score": int(round(sc)),
                    "channel": ch,
                    "type": "클레임" if is_claim else "단순",
                    "manager": rec["manager"],
                    "reason": rec["reason"],
                    "fault": rec["fault"],
                    "tags": tags_s[:60],
                }
            )

    # 2. AI (ALF) by month & by week
    ai_by_month = defaultdict(_empty_ai)
    ai_by_week = defaultdict(_empty_ai)

    cur.execute(
        """
        SELECT substr(managedAt, 1, 7) as ym,
               substr(managedAt, 1, 4) as yr,
               week,
               LOWER(COALESCE(mediumName, '')) as med,
               COALESCE(tags, '') as tags,
               SUM(CASE WHEN is_ai_inflow = 1 THEN 1 ELSE 0 END) as ai_in,
               SUM(CASE WHEN is_ai_completed = 1 THEN 1 ELSE 0 END) as ai_cmp,
               SUM(CASE WHEN is_ai_transferred = 1 THEN 1 ELSE 0 END) as ai_tr
        FROM userchat
        WHERE managedAt >= '2025-01-01'
          AND COALESCE(__source_file, '') != 'API:Channel.io v5'
        GROUP BY ym, yr, week, med, tags
        """
    )
    for ym, yr, wk, med, tags_s, ai_in, ai_cmp, ai_tr in cur.fetchall():
        ai_in = int(ai_in or 0)
        ai_cmp = int(ai_cmp or 0)
        ai_tr = int(ai_tr or 0)
        is_info_tag = any(p.strip() in INFO_AI_TAGS for p in str(tags_s).split(",") if p.strip())
        wkey = _norm_week_key(yr, wk)
        targets = []
        if ym:
            targets.append(ai_by_month[ym])
        if wkey:
            targets.append(ai_by_week[wkey])
        for d in targets:
            d["ai_inflow"] += ai_in
            d["ai_completed"] += ai_cmp
            d["ai_transferred"] += ai_tr
            if is_info_tag:
                d["info_in"] += ai_in
                d["info_cmp"] += ai_cmp
            if med == "appnavertalk":
                d["naver_in"] += ai_in
                d["naver_cmp"] += ai_cmp
            elif med in ("", "native", "appkakao"):
                d["chat_in"] += ai_in
                d["chat_cmp"] += ai_cmp

    # Transfer TOP tags by year & by month
    cur.execute(
        """
        SELECT substr(managedAt, 1, 4) as yr, tags, COUNT(*) as cnt
        FROM userchat
        WHERE managedAt >= '2025-01-01'
          AND is_ai_transferred = 1
          AND tags IS NOT NULL AND TRIM(tags) != ''
        GROUP BY yr, tags
        ORDER BY yr, cnt DESC
        """
    )
    tmp_tags = defaultdict(list)
    for yr, tag, cnt in cur.fetchall():
        if len(tmp_tags[yr]) < 15:
            tmp_tags[yr].append({"tag": tag, "count": int(cnt)})

    return (
        dict(csat_by_month),
        dict(csat_by_week),
        low_items,
        ai_by_month,
        ai_by_week,
        dict(tmp_tags),
        chat_week_map,
    )


def _scan_raw_excels_for_frt_and_alfcx(ai_by_month, ai_by_week, chat_week_map):
    valid_by_month = defaultdict(_empty_valid)
    valid_by_week = defaultdict(_empty_valid)
    valid_delay_items = []

    if openpyxl is None:
        return dict(valid_by_month), dict(valid_by_week), valid_delay_items

    roots = _find_data_roots()
    if not roots:
        return dict(valid_by_month), dict(valid_by_week), valid_delay_items
    root = roots[0]

    files_to_scan = []
    dir_25 = os.path.join(root, "25년", "raw", "채널톡 데이터 원본")
    if os.path.isdir(dir_25):
        for fn in ["2025_1월~2025_6월.xlsx", "2025_7월~2025_12월.xlsx"]:
            fp = os.path.join(dir_25, fn)
            if os.path.exists(fp):
                files_to_scan.append(("2025", fp))

    for yr_short, yr_full in [("26년", "2026"), ("27년", "2027")]:
        dir_y = os.path.join(root, yr_short, "raw", "채널톡 데이터 원본")
        if os.path.isdir(dir_y):
            for fp in sorted(glob.glob(os.path.join(dir_y, f"{yr_full}[0-9][0-9].xlsx"))):
                files_to_scan.append((yr_full, fp))

    seen_ids = set()
    for yr_str, fpath in files_to_scan:
        try:
            wb = openpyxl.load_workbook(fpath, read_only=True, data_only=True)
        except Exception:
            continue

        sheet_name = None
        for s in wb.sheetnames:
            sl = s.lower()
            if "userchat" in sl and "meet" not in sl and "tag" not in sl:
                sheet_name = s
                break
        if not sheet_name:
            wb.close()
            continue

        ws = wb[sheet_name]
        it = ws.iter_rows(values_only=True)
        try:
            header = [str(c).strip() if c is not None else "" for c in next(it)]
        except StopIteration:
            wb.close()
            continue
        if header and header[0] != "id":
            header[0] = "id"
        idx = {h: i for i, h in enumerate(header) if h}
        is_old_2025 = "operationWaitingTime" in idx and "timeToFirstAnswerInOperation" not in idx

        for r in it:
            cid = r[idx["id"]] if "id" in idx else None
            if not cid or cid in seen_ids:
                continue
            seen_ids.add(cid)

            direction = str(r[idx["direction"]] or "").upper() if "direction" in idx else ""
            if direction == "OUTBOUND":
                continue

            if is_old_2025:
                ym = str(r[idx["firstOpenedAt"]] or r[idx.get("createdAt", 0)] or "")[:7]
            else:
                ym = str(r[idx["managedAt"]] or "")[:7] if "managedAt" in idx else ""
            if not ym.startswith(yr_str + "-"):
                continue

            wkey = chat_week_map.get(cid, "")

            # 1) alfCxScore (KPI #5)
            if "alfCxScore" in idx:
                cx_v = _to_float(r[idx["alfCxScore"]])
                if cx_v is not None and cx_v > 0:
                    targets_ai = [ai_by_month[ym]]
                    if wkey:
                        targets_ai.append(ai_by_week[wkey])
                    for ad in targets_ai:
                        ad["cx_eval"] += 1
                        ad["cx_sum"] += cx_v
                        if cx_v >= 4.0:
                            ad["cx_pass4"] += 1
                        elif cx_v < 3.0:
                            ad["cx_low3"] += 1

            # 2) KPI #2 (24h Valid Answer)
            tags = str(r[idx["tags"]] or "") if "tags" in idx else ""
            if any(k in tags for k in ["협력사", "제휴사", "택배", "리셀러", "물류", "테스트"]):
                continue

            med = str(r[idx["mediumName"]] or "").strip().lower() if "mediumName" in idx else ""
            if med not in ("", "native", "appnavertalk", "appkakao", "phonenumber", "phone_number", "phone"):
                continue
            ch = "전화" if med in ("phonenumber", "phone_number", "phone") else ("네이버톡톡" if med == "appnavertalk" else "채팅")
            is_missed_tag = any(k in tags for k in ["부재", "상담시간외", "인입후끊김"])

            targets_v = [valid_by_month[ym]]
            if wkey:
                targets_v.append(valid_by_week[wkey])

            if is_old_2025:
                if ch == "전화":
                    continue
                first_rep = r[idx["firstRepliedAtAfterOpen"]] if "firstRepliedAtAfterOpen" in idx else None
                if not first_rep:
                    continue
                t_op = _parse_hms_str(r[idx["operationWaitingTime"]])
                if t_op is None and "waitingTime" in idx:
                    t_op = _parse_hms_str(r[idx["waitingTime"]])
                if t_op is None:
                    continue
                for vd in targets_v:
                    vd["np_tot"] += 1
                    if ch == "채팅":
                        vd["chat_tot"] += 1
                    else:
                        vd["naver_tot"] += 1
                    if t_op <= 7200:
                        vd["np_ok2"] += 1
                    if t_op <= 28800:
                        vd["np_ok8"] += 1
                        if ch == "채팅":
                            vd["chat_ok8"] += 1
                        else:
                            vd["naver_ok8"] += 1
                    elif t_op <= 86400:
                        vd["np_ok24"] += 1
                    else:
                        vd["np_over24"] += 1
            else:
                assignee = r[idx["assigneeId"]] if "assigneeId" in idx else None
                alf = str(r[idx["alfTriggered"]] or "").lower() == "true" if "alfTriggered" in idx else False
                first_ans = r[idx["firstAnsweredAt"]] if "firstAnsweredAt" in idx else None

                if not assignee and alf and not first_ans:
                    continue
                if is_missed_tag and not first_ans:
                    continue

                t_op = _to_float(r[idx["timeFromFirstOpenToFirstAnswerInOperation"]]) if "timeFromFirstOpenToFirstAnswerInOperation" in idx else None
                if t_op is None and "timeToFirstAnswerInOperation" in idx:
                    t_op = _to_float(r[idx["timeToFirstAnswerInOperation"]])

                t_cls = _to_float(r[idx["timeFromFirstOpenToFirstCloseInOperation"]]) if "timeFromFirstOpenToFirstCloseInOperation" in idx else None
                if t_cls is None and "timeToFirstCloseInOperation" in idx:
                    t_cls = _to_float(r[idx["timeToFirstCloseInOperation"]])

                t_snz = _to_float(r[idx["totalSnoozedTimeInOperation"]]) if "totalSnoozedTimeInOperation" in idx else 0.0
                t_snz = t_snz or 0.0
                has_snooze = ("snoozedAt" in idx and r[idx["snoozedAt"]] not in (None, "")) or (t_snz > 0)

                # 스톱워치 공식: 순수 진행중 영업시간 = 최초 종료 - 총 보류 (미종료 건은 최초 답변 기준 폴백)
                t_active = max(0.0, t_cls - t_snz) if t_cls is not None else t_op

                if ch == "전화":
                    if not first_ans:
                        continue
                    for vd in targets_v:
                        vd["ph_tot"] += 1
                        if t_op is not None and t_op <= 28800:
                            vd["ph_ok8"] += 1
                else:
                    for vd in targets_v:
                        vd["np_tot"] += 1
                        if ch == "채팅":
                            vd["chat_tot"] += 1
                        else:
                            vd["naver_tot"] += 1
                        if has_snooze:
                            vd["np_snooze"] += 1
                        if t_cls is not None and t_cls <= 28800:
                            vd["np_close8"] += 1

                        if not first_ans and t_cls is None:
                            vd["np_no_ans"] += 1
                        else:
                            if t_op is not None and t_op <= 7200:
                                vd["np_ok2"] += 1
                            if t_active is not None and t_active <= 28800:
                                vd["np_ok8"] += 1
                                if ch == "채팅":
                                    vd["chat_ok8"] += 1
                                else:
                                    vd["naver_ok8"] += 1
                            elif t_active is not None and t_active <= 86400:
                                vd["np_ok24"] += 1
                            else:
                                vd["np_over24"] += 1

                    # 지연(순수 진행중 > 8시간) 원문 리스트 수집 (2026년 이후)
                    if yr_str >= "2026" and t_active is not None and t_active > 28800:
                        raw_dt = r[idx["managedAt"]] if "managedAt" in idx else ""
                        dt_s = str(raw_dt)[:10] if raw_dt else f"{ym}-01"
                        valid_delay_items.append(
                            {
                                "date": dt_s,
                                "ym": ym,
                                "week": wkey,
                                "chat_id": str(cid or ""),
                                "channel": ch,
                                "tags": str(tags or "")[:50],
                                "fa_h": round(t_op / 3600.0, 1) if t_op is not None else None,
                                "fc_h": round(t_cls / 3600.0, 1) if t_cls is not None else None,
                                "sn_h": round(t_snz / 3600.0, 1),
                                "act_h": round(t_active / 3600.0, 1),
                            }
                        )

        wb.close()

    valid_delay_items.sort(key=lambda x: (x["date"], x["act_h"]), reverse=True)
    return dict(valid_by_month), dict(valid_by_week), valid_delay_items[:300]


def _parse_kr_date_str(s):
    s = str(s or "").strip()
    m = re.search(r"(\d{2,4})[.년\-\s]+(\d{1,2})[.월\-\s]+(\d{1,2})", s)
    if not m:
        return ""
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    if not (2020 <= y <= 2035 and 1 <= mo <= 12 and 1 <= d <= 31):
        return ""
    return f"{y:04d}-{mo:02d}-{d:02d}"


ALF_BOARD_CSV_URL = "https://docs.google.com/spreadsheets/d/1mxEyU4WRbGnOxu7cKnJyUowd3bpOFeXcNSfN2GyjsIA/export?format=csv&gid=1161341563"

# 지식·안내형 10대 핵심 문의 (전산 처리 필수인 취소/반품/배송변경/클레임 제외, 문서 보강으로 AI가 직접 완결 가능한 영역)
INFO_AI_TAGS = {
    "단순/제품문의/사용방법",
    "단순/제품문의/추천-비교",
    "단순/자사몰/가입-탈퇴",
    "단순/구매문의/입고일정",
    "단순/제품문의/제품정보",
    "단순/구매문의/마음박스",
    "단순/구매문의/이벤트-행사",
    "단순/구매문의/마일리지-쿠폰",
    "단순/구매문의/구매처",
    "단순/제품문의/제조일자",
}

# 3단계 실무자 뷰: 문서 보강으로 해결률을 즉시 끌어올릴 수 있는 안내형 핵심 6대 타겟
CORE_AI_TAGS = [
    ("단순/구매문의/이벤트-행사", "이벤트·행사"),
    ("단순/제품문의/제품정보", "제품 정보"),
    ("단순/구매문의/입고일정", "입고 일정"),
    ("단순/구매문의/구매처", "구매처 안내"),
    ("단순/제품문의/제조일자", "제조일자·유통기한"),
    ("단순/구매문의/마일리지-쿠폰", "마일리지·쿠폰"),
]


def _fetch_alf_monitoring_board(date_week_map=None):
    """
    ALF 모니터링 보드(구글 시트 실시간 CSV -> 실패 시 로컬 캐시 JSON 폴백) 파싱:
    월별/주차별 등록/완료/미완료/평균 소요일/항목별 분포 + 미완료 이슈 리스트 반환.
    """
    import csv
    import json

    date_week_map = date_week_map or {}
    rows = []
    # 1) 실시간 CSV 시도
    try:
        req = urllib.request.Request(ALF_BOARD_CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw_txt = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")
        csv_rows = list(csv.reader(io.StringIO(raw_txt)))
        hdr_idx = next((i for i, r in enumerate(csv_rows[:15]) if any(str(c).strip().upper() == "NO." for c in r)), -1)
        if hdr_idx >= 0:
            col0 = next((j for j, c in enumerate(csv_rows[hdr_idx]) if str(c).strip().upper() == "NO."), 1)
            rows = [r[col0:] for r in csv_rows[hdr_idx + 1:]]
    except Exception:
        pass

    # 2) 폴백: 로컬 캐시 JSON (B8:M280 기준, rows[0]가 헤더)
    if not rows:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        for cand in [
            os.path.join(base_dir, "data", "alf_monitoring_board_cache.json"),
            "/app/data/alf_monitoring_board_cache.json",
            r"X:\_개발소스_백업\최신소스\data\alf_monitoring_board_cache.json",
        ]:
            if os.path.exists(cand):
                try:
                    raw = json.load(open(cand, encoding="utf-8-sig"))
                    arr = raw.get("values", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
                    if len(arr) > 1:
                        rows = arr[1:]
                        break
                except Exception:
                    pass

    dev_by_month = {}
    dev_by_week = {}
    pending_items = []

    def _empty_dev():
        return {
            "total": 0,
            "done": 0,
            "pending": 0,
            "days_sum": 0.0,
            "days_cnt": 0,
            "recur_checked": 0,
            "recur_ok": 0,
            "recur_fail": 0,
            "cats": {},
        }

    for r in rows:
        if not r or len(r) < 8:
            continue
        padded = list(r) + [""] * 14
        no, reg_s, mgr, link, issue, cat, detail, status, st_s, end_s, note, dur_s, recur_s = padded[:13]
        reg_dt = _parse_kr_date_str(reg_s)
        end_dt = _parse_kr_date_str(end_s)
        st_dt = _parse_kr_date_str(st_s)
        eff_dt = end_dt or reg_dt
        if not eff_dt or eff_dt < "2025-01-01":
            continue
        ym = eff_dt[:7]
        wkey = date_week_map.get(eff_dt, "")
        st_clean = str(status or "").strip()
        cat_clean = str(cat or "").strip() or "기타"
        is_done = (st_clean == "완료")
        recur_clean = str(recur_s or "").strip()
        recur_state = None  # "ok" (미재발/해결) | "fail" (재발) | None (미체크)
        if is_done and recur_clean:
            if "미재발" in recur_clean or "해결" in recur_clean or "정상" in recur_clean or "없음" in recur_clean or recur_clean.upper() in ("O", "OK", "PASS"):
                recur_state = "ok"
            elif "재발" in recur_clean or recur_clean.upper() in ("X", "FAIL"):
                recur_state = "fail"

        diff_d = None
        if is_done and st_dt and end_dt:
            try:
                from datetime import datetime as _dt
                diff_d = max(0, (_dt.strptime(end_dt, "%Y-%m-%d") - _dt.strptime(st_dt, "%Y-%m-%d")).days)
            except Exception:
                diff_d = None

        targets_b = [dev_by_month.setdefault(ym, _empty_dev())]
        if wkey:
            targets_b.append(dev_by_week.setdefault(wkey, _empty_dev()))

        for b in targets_b:
            b["total"] += 1
            b["cats"][cat_clean] = b["cats"].get(cat_clean, 0) + 1
            if is_done:
                b["done"] += 1
                if diff_d is not None:
                    b["days_sum"] += diff_d
                    b["days_cnt"] += 1
                if recur_state == "ok":
                    b["recur_checked"] += 1
                    b["recur_ok"] += 1
                elif recur_state == "fail":
                    b["recur_checked"] += 1
                    b["recur_fail"] += 1
            else:
                b["pending"] += 1

        if not is_done:
            pending_items.append(
                {
                    "no": str(no or "").strip(),
                    "date": reg_dt or eff_dt,
                    "ym": ym,
                    "week": wkey,
                    "manager": str(mgr or "").strip(),
                    "category": cat_clean,
                    "issue": str(issue or "").strip().replace("\n", " ")[:80],
                    "status": st_clean or "진행 중",
                    "link": str(link or "").strip() if str(link or "").strip().startswith("http") else "",
                }
            )

    pending_items.sort(key=lambda x: x["date"], reverse=True)
    return dev_by_month, dev_by_week, pending_items[:30]


def _compute_core_ai_tags_monthly(conn):
    """핵심 이관 TOP 5 태그별 월간·주차별 ALF 자체해결률 추이"""
    cur = conn.cursor()
    tag_keys = [t[0] for t in CORE_AI_TAGS]
    tag_set = set(tag_keys)
    by_tag = {t[0]: {"tag": t[0], "label": t[1], "by_month": {}, "by_week": {}} for t in CORE_AI_TAGS}

    cur.execute(
        """
        SELECT substr(managedAt, 1, 7) as ym, substr(managedAt, 1, 4) as yr, week, tags,
               SUM(CASE WHEN is_ai_inflow = 1 THEN 1 ELSE 0 END) as ai_in,
               SUM(CASE WHEN is_ai_completed = 1 THEN 1 ELSE 0 END) as ai_cmp
        FROM userchat
        WHERE managedAt >= '2025-01-01'
          AND is_ai_inflow = 1
          AND COALESCE(__source_file, '') != 'API:Channel.io v5'
          AND tags IS NOT NULL AND TRIM(tags) != ''
        GROUP BY ym, yr, week, tags
        """
    )
    for ym, yr, wk, tags_s, ai_in, ai_cmp in cur.fetchall():
        wkey = _norm_week_key(yr, wk) if wk else ""
        for part in [p.strip() for p in str(tags_s).split(",") if p.strip()]:
            if part in tag_set:
                if ym:
                    bm = by_tag[part]["by_month"].setdefault(ym, {"in": 0, "cmp": 0})
                    bm["in"] += int(ai_in or 0)
                    bm["cmp"] += int(ai_cmp or 0)
                if wkey:
                    bw = by_tag[part]["by_week"].setdefault(wkey, {"in": 0, "cmp": 0})
                    bw["in"] += int(ai_in or 0)
                    bw["cmp"] += int(ai_cmp or 0)

    return [by_tag[t[0]] for t in CORE_AI_TAGS]


def compute_kpi_2027_analytics(conn, recontact_analytics=None):
    (
        csat_by_month,
        csat_by_week,
        csat_low_items,
        ai_by_month,
        ai_by_week,
        transfer_tags_by_year,
        chat_week_map,
    ) = _compute_csat_and_ai_from_db(conn)

    # 날짜(YYYY-MM-DD) -> 운영주차(YYYY-Wxx) 매핑 생성
    cur = conn.cursor()
    date_week_map = {}
    for dt_s, yr_s, wk_s in cur.execute(
        "SELECT substr(managedAt,1,10), substr(managedAt,1,4), week FROM userchat WHERE managedAt >= '2025-01-01' AND week IS NOT NULL GROUP BY 1,2,3"
    ).fetchall():
        if dt_s and wk_s:
            date_week_map[dt_s] = _norm_week_key(yr_s, wk_s)

    valid_by_month, valid_by_week, valid_delay_items = _scan_raw_excels_for_frt_and_alfcx(ai_by_month, ai_by_week, chat_week_map)
    ai_dev_by_month, ai_dev_by_week, ai_pending_items = _fetch_alf_monitoring_board(date_week_map)
    ai_core_tags_monthly = _compute_core_ai_tags_monthly(conn)

    if recontact_analytics:
        # ① 24시간 이상 경과 + 단순 감사/자체해결 제외 "진짜 연락 약속 미회신" 건만 KPI 2 차감
        cases_7d = recontact_analytics.get("windows", {}).get("7d", {}).get("cases", [])
        if cases_7d:
            pf_by_m = defaultdict(int)
            pf_by_w = defaultdict(int)
            for c in cases_7d:
                if not c.get("is_callback_promise") or c.get("outbound_attempted"):
                    continue
                if float(c.get("hours") or 0) < 24.0:
                    continue
                issue_s = str(c.get("curr_issue") or "").strip()
                if any(kw in issue_s for kw in ("답변 감사", "확인 안해주셔도", "따로 확인 안", "해결됐", "해결되었")):
                    continue
                ym_c = str(c.get("month") or "")
                wk_c = str(c.get("week") or "")
                yr_c = str(c.get("year") or "")
                if ym_c:
                    pf_by_m[ym_c] += 1
                if wk_c:
                    pf_by_w[_norm_week_key(yr_c, wk_c)] += 1
            for ym, cnt in pf_by_m.items():
                if ym in valid_by_month:
                    valid_by_month[ym]["promise_fail"] = cnt
            for wk, cnt in pf_by_w.items():
                if wk in valid_by_week:
                    valid_by_week[wk]["promise_fail"] = cnt
        else:
            m_rc = recontact_analytics.get("windows", {}).get("7d", {}).get("by_month", {})
            for ym, d in m_rc.items():
                if ym in valid_by_month:
                    valid_by_month[ym]["promise_fail"] = int(d.get("callback_no_ob", 0) or 0)
            w_rc = recontact_analytics.get("windows", {}).get("7d", {}).get("by_week", {})
            for wk, d in w_rc.items():
                if wk in valid_by_week:
                    valid_by_week[wk]["promise_fail"] = int(d.get("callback_no_ob", 0) or 0)

    for bucket_map in [csat_by_month, csat_by_week]:
        for d in bucket_map.values():
            d["score_sum"] = round(d["score_sum"], 2)
            d["simple_sum"] = round(d["simple_sum"], 2)
            d["claim_sum"] = round(d["claim_sum"], 2)
    for bucket_map in [ai_by_month, ai_by_week]:
        for d in bucket_map.values():
            d["cx_sum"] = round(d["cx_sum"], 2)

    ai_by_month = dict(ai_by_month)
    ai_by_week = dict(ai_by_week)
    all_months = sorted(set(list(csat_by_month.keys()) + list(valid_by_month.keys()) + list(ai_by_month.keys())))
    all_weeks = sorted(set(list(csat_by_week.keys()) + list(valid_by_week.keys()) + list(ai_by_week.keys())))
    years = sorted(set(m[:4] for m in all_months if len(m) >= 4))

    return {
        "years": years,
        "months": all_months,
        "weeks": all_weeks,
        "targets": {
            "csat_rate": 85.0,
            "csat_avg": 4.3,
            "csat_min_sample": 100,
            "valid_answer_rate": 95.0,
            "valid_answer_stretch_a": 98.0,
            "valid_answer_stretch_b": 99.0,
            "recontact_rate": 1.5,
            "recontact_stretch": 1.0,
            "ai_info_rate": 65.0,
            "ai_recur_prevent_rate": 90.0,
            "ai_quality_rate": 80.0,
            "ai_self_rate": 45.0,
            "ai_naver_rate": 42.0,
            "ai_dev_done_rate": 95.0,
            "ai_dev_monthly_target": 10,
        },
        "csat": {
            "by_month": csat_by_month,
            "by_week": csat_by_week,
            "low_items": csat_low_items,
        },
        "valid_answer": {
            "by_month": valid_by_month,
            "by_week": valid_by_week,
            "delay_items": valid_delay_items,
        },
        "ai": {
            "by_month": ai_by_month,
            "by_week": ai_by_week,
            "transfer_top_tags": transfer_tags_by_year,
            "dev_by_month": ai_dev_by_month,
            "dev_by_week": ai_dev_by_week,
            "pending_items": ai_pending_items,
            "core_tags_monthly": ai_core_tags_monthly,
        },
    }
