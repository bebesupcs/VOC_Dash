# -*- coding: utf-8 -*-
"""
kpi_2027_analytics.py
베베숲 CX팀 2027년 5대 KPI 종합 현황판 데이터 산출 엔진

산출 항목:
  1. 상담 후 고객만족도 CSAT (가중치 30%) — DB profile_csat (+ 구글 시트 보강)
  2. 24시간 내 최초 유효 답변율 (가중치 20%) — 채널톡 원본 InOperation + snoozedAt + 확인약속 미발신 차감 (안 A/B 토글)
  3. 동일 사유 7일 내 실질 재인입율 (가중치 20%) — RECONTACT_ANALYTICS 연동
  4. 품질 이슈 후속 조치·효과 검증률 (가중치 20%) — 추후 정의 예정 (플레이스홀더)
  5. AI 상담 운영 분석 및 콘텐츠 개선 관리 (가중치 10%) — ALF 자체 처리율 + alfCxScore + 이관 TOP 태그
"""

import glob
import os
import re
import sqlite3
from collections import Counter, defaultdict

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


def _compute_csat_and_ai_from_db(conn):
    cur = conn.cursor()

    # 1. CSAT monthly + low score items
    csat_by_month = defaultdict(
        lambda: {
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
    )

    cur.execute(
        """
        SELECT substr(managedAt, 1, 7) as ym,
               COUNT(*) as total,
               SUM(CASE WHEN is_agent_handled = 1 THEN 1 ELSE 0 END) as ag_cnt,
               SUM(CASE WHEN is_agent_handled = 1 AND (mediumName IS NULL OR TRIM(mediumName) = '') THEN 1 ELSE 0 END) as chat_ag
        FROM userchat
        WHERE managedAt >= '2025-01-01'
        GROUP BY ym
        """
    )
    for ym, total, ag_cnt, chat_ag in cur.fetchall():
        if not ym:
            continue
        csat_by_month[ym]["agent_handled"] = int(ag_cnt or 0)
        csat_by_month[ym]["chat_agent"] = int(chat_ag or 0)

    cur.execute(
        """
        SELECT u.id, substr(u.managedAt, 1, 10) as dt, substr(u.managedAt, 1, 7) as ym,
               u.profile_csat, u.tags, u.tag_a, u.mediumName, COALESCE(m.name, u.assigneeId, '') as mgr
        FROM userchat u
        LEFT JOIN manager m ON u.assigneeId = m.id
        WHERE u.managedAt >= '2025-01-01' AND u.profile_csat IS NOT NULL
        ORDER BY u.managedAt DESC
        """
    )
    low_items = []
    for cid, dt, ym, score, tags, tag_a, med, mgr in cur.fetchall():
        if not ym or score is None:
            continue
        tags_s = tags or ""
        if "테스트" in tags_s:
            continue
        sc = float(score)
        sc_int = str(max(1, min(5, int(round(sc)))))
        is_claim = ("클레임" in tags_s) or ("불만" in tags_s) or ("클레임" in (tag_a or ""))
        d = csat_by_month[ym]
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
        if sc <= 3.0 and len(low_items) < 30:
            ch = "전화" if (med or "").lower() == "phonenumber" else ("네이버톡톡" if (med or "").lower() == "appnavertalk" else "채팅")
            low_items.append(
                {
                    "date": dt,
                    "ym": ym,
                    "chat_id": cid,
                    "score": int(round(sc)),
                    "channel": ch,
                    "type": "클레임" if is_claim else "단순",
                    "manager": mgr,
                    "tags": tags_s[:60],
                }
            )

    # 2. AI (ALF) monthly & channel breakdown + transfer TOP tags
    ai_by_month = defaultdict(
        lambda: {
            "ai_inflow": 0,
            "ai_completed": 0,
            "ai_transferred": 0,
            "chat_in": 0,
            "chat_cmp": 0,
            "naver_in": 0,
            "naver_cmp": 0,
            "cx_eval": 0,
            "cx_pass4": 0,
            "cx_low3": 0,
            "cx_sum": 0.0,
        }
    )

    cur.execute(
        """
        SELECT substr(managedAt, 1, 7) as ym,
               LOWER(COALESCE(mediumName, '')) as med,
               SUM(CASE WHEN is_ai_inflow = 1 THEN 1 ELSE 0 END) as ai_in,
               SUM(CASE WHEN is_ai_completed = 1 THEN 1 ELSE 0 END) as ai_cmp,
               SUM(CASE WHEN is_ai_transferred = 1 THEN 1 ELSE 0 END) as ai_tr
        FROM userchat
        WHERE managedAt >= '2025-01-01'
        GROUP BY ym, med
        """
    )
    for ym, med, ai_in, ai_cmp, ai_tr in cur.fetchall():
        if not ym:
            continue
        d = ai_by_month[ym]
        ai_in = int(ai_in or 0)
        ai_cmp = int(ai_cmp or 0)
        ai_tr = int(ai_tr or 0)
        d["ai_inflow"] += ai_in
        d["ai_completed"] += ai_cmp
        d["ai_transferred"] += ai_tr
        if med == "appnavertalk":
            d["naver_in"] += ai_in
            d["naver_cmp"] += ai_cmp
        elif med != "phonenumber":
            d["chat_in"] += ai_in
            d["chat_cmp"] += ai_cmp

    # Transfer TOP tags by year
    transfer_tags_by_year = {}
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
    transfer_tags_by_year = dict(tmp_tags)

    return dict(csat_by_month), low_items, dict(ai_by_month), transfer_tags_by_year


def _scan_raw_excels_for_frt_and_alfcx(ai_by_month):
    """
    Scan 2025 & 2026+ ChannelTalk raw Excel files for:
      - KPI #2: InOperation 1-business-day (8h) & 24h answer/close/snooze metrics
      - KPI #5: alfCxScore (AI quality score >= 4.0 pass rate)
    """
    valid_by_month = defaultdict(
        lambda: {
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
        }
    )

    if openpyxl is None:
        return dict(valid_by_month)

    roots = _find_data_roots()
    if not roots:
        return dict(valid_by_month)
    root = roots[0]

    # Collect 2025 & 2026+ raw files cleanly
    files_to_scan = []
    # 2025
    dir_25 = os.path.join(root, "25년", "raw", "채널톡 데이터 원본")
    if os.path.isdir(dir_25):
        for fn in ["2025_1월~2025_6월.xlsx", "2025_7월~2025_12월.xlsx"]:
            fp = os.path.join(dir_25, fn)
            if os.path.exists(fp):
                files_to_scan.append(("2025", fp))

    # 2026, 2027 ...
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

            # 1) alfCxScore (KPI #5)
            if "alfCxScore" in idx:
                cx_v = _to_float(r[idx["alfCxScore"]])
                if cx_v is not None and cx_v > 0:
                    ad = ai_by_month.setdefault(
                        ym,
                        {
                            "ai_inflow": 0,
                            "ai_completed": 0,
                            "ai_transferred": 0,
                            "chat_in": 0,
                            "chat_cmp": 0,
                            "naver_in": 0,
                            "naver_cmp": 0,
                            "cx_eval": 0,
                            "cx_pass4": 0,
                            "cx_low3": 0,
                            "cx_sum": 0.0,
                        },
                    )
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
            ch = "전화" if med == "phonenumber" else ("네이버톡톡" if med == "appnavertalk" else "채팅")
            is_missed_tag = any(k in tags for k in ["부재", "상담시간외", "인입후끊김"])

            vd = valid_by_month[ym]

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
                    continue  # AI-only
                if is_missed_tag and not first_ans:
                    continue  # Missed/after-hours

                t_op = _to_float(r[idx["timeFromFirstOpenToFirstAnswerInOperation"]]) if "timeFromFirstOpenToFirstAnswerInOperation" in idx else None
                if t_op is None and "timeToFirstAnswerInOperation" in idx:
                    t_op = _to_float(r[idx["timeToFirstAnswerInOperation"]])

                t_cls = _to_float(r[idx["timeFromFirstOpenToFirstCloseInOperation"]]) if "timeFromFirstOpenToFirstCloseInOperation" in idx else None
                if t_cls is None and "timeToFirstCloseInOperation" in idx:
                    t_cls = _to_float(r[idx["timeToFirstCloseInOperation"]])

                has_snooze = ("snoozedAt" in idx and r[idx["snoozedAt"]] not in (None, ""))

                if ch == "전화":
                    if not first_ans:
                        continue
                    vd["ph_tot"] += 1
                    if t_op is not None and t_op <= 28800:
                        vd["ph_ok8"] += 1
                else:
                    vd["np_tot"] += 1
                    if ch == "채팅":
                        vd["chat_tot"] += 1
                    else:
                        vd["naver_tot"] += 1
                    if has_snooze:
                        vd["np_snooze"] += 1
                    if t_cls is not None and t_cls <= 28800:
                        vd["np_close8"] += 1

                    if not first_ans:
                        vd["np_no_ans"] += 1
                    else:
                        if t_op is not None and t_op <= 7200:
                            vd["np_ok2"] += 1
                        if t_op is not None and t_op <= 28800:
                            vd["np_ok8"] += 1
                            if ch == "채팅":
                                vd["chat_ok8"] += 1
                            else:
                                vd["naver_ok8"] += 1
                        elif t_op is not None and t_op <= 86400:
                            vd["np_ok24"] += 1
                        else:
                            vd["np_over24"] += 1

        wb.close()

    return dict(valid_by_month)


def compute_kpi_2027_analytics(conn, recontact_analytics=None):
    csat_by_month, csat_low_items, ai_by_month, transfer_tags_by_year = _compute_csat_and_ai_from_db(conn)
    valid_by_month = _scan_raw_excels_for_frt_and_alfcx(ai_by_month)

    # Pull monthly callback_no_ob from recontact_analytics (7d window)
    promise_fail_by_month = defaultdict(int)
    if recontact_analytics:
        m_rc = recontact_analytics.get("windows", {}).get("7d", {}).get("by_month", {})
        for ym, d in m_rc.items():
            promise_fail_by_month[ym] = int(d.get("callback_no_ob", 0) or 0)

    # Round floats nicely
    for ym, d in csat_by_month.items():
        d["score_sum"] = round(d["score_sum"], 2)
        d["simple_sum"] = round(d["simple_sum"], 2)
        d["claim_sum"] = round(d["claim_sum"], 2)
    for ym, d in ai_by_month.items():
        d["cx_sum"] = round(d["cx_sum"], 2)
    for ym, d in valid_by_month.items():
        d["promise_fail"] = promise_fail_by_month.get(ym, 0)

    all_months = sorted(set(list(csat_by_month.keys()) + list(valid_by_month.keys()) + list(ai_by_month.keys())))
    years = sorted(set(m[:4] for m in all_months if len(m) >= 4))

    return {
        "years": years,
        "months": all_months,
        "targets": {
            "csat_rate": 85.0,
            "csat_avg": 4.3,
            "csat_min_sample": 100,
            "valid_answer_rate": 95.0,
            "valid_answer_stretch_a": 98.0,
            "valid_answer_stretch_b": 99.0,
            "recontact_rate": 1.5,
            "recontact_stretch": 1.0,
            "ai_quality_rate": 85.0,
            "ai_self_rate": 45.0,
            "ai_naver_rate": 42.0,
        },
        "csat": {
            "by_month": csat_by_month,
            "low_items": csat_low_items,
        },
        "valid_answer": {
            "by_month": valid_by_month,
        },
        "ai": {
            "by_month": ai_by_month,
            "transfer_top_tags": transfer_tags_by_year,
        },
    }


if __name__ == "__main__":
    import json
    db = r"C:\Users\hshwa\AppData\Local\Temp\channeltalk_voc_local.db"
    if not os.path.exists(db):
        db = r"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db"
    conn = sqlite3.connect(db)
    res = compute_kpi_2027_analytics(conn)
    conn.close()
    print("Years:", res["years"], "| Months:", len(res["months"]))
    for y in res["years"]:
        ms = [m for m in res["months"] if m.startswith(y)]
        csat_r = sum(res["csat"]["by_month"].get(m, {}).get("resp", 0) for m in ms)
        va_np_t = sum(res["valid_answer"]["by_month"].get(m, {}).get("np_tot", 0) for m in ms)
        va_np_ok = sum(res["valid_answer"]["by_month"].get(m, {}).get("np_ok8", 0) for m in ms)
        ai_in = sum(res["ai"]["by_month"].get(m, {}).get("ai_inflow", 0) for m in ms)
        ai_cmp = sum(res["ai"]["by_month"].get(m, {}).get("ai_completed", 0) for m in ms)
        cx_ev = sum(res["ai"]["by_month"].get(m, {}).get("cx_eval", 0) for m in ms)
        cx_p4 = sum(res["ai"]["by_month"].get(m, {}).get("cx_pass4", 0) for m in ms)
        print(f"  [{y}] CSAT응답={csat_r} | 비전화1일유효={va_np_ok}/{va_np_t} ({va_np_ok/va_np_t*100 if va_np_t else 0:.2f}%) | AI자체={ai_cmp}/{ai_in} ({ai_cmp/ai_in*100 if ai_in else 0:.1f}%) | AI품질4+={cx_p4}/{cx_ev} ({cx_p4/cx_ev*100 if cx_ev else 0:.1f}%)")
