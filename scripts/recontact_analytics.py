# -*- coding: utf-8 -*-
"""
recontact_analytics.py
베베숲 CX팀 옴니채널(전화 + 채팅 + 네이버톡톡) 재인입율 분석 엔진 (v3 MECE 정밀 분류)

[확정 운영 기준 v3]
1. 분석 윈도우: 7일 이내 (기본) / 3일(72시간) 이내 (필터)
2. 분석 채널: 전화 + 채팅 + 네이버톡톡 전 채널 통합 (교차 채널 재인입 포함)
3. 제휴사/택배/업체 분리: KPI 모수·재인입 제외, 건수 별도 표시
4. 정상 프로세스 및 비재인입 제외 (공백 무시 정규화 매칭):
   - ① 당사 발신 부재 회신: 72h 이내 당사 미응대 발신 존재 OR 고객이 '부재중/부재내역/전화와서/연락와서'로 회신
   - ② IVR·AI(ALF) 이관 / 동시진행: IVR 자동안내(상담종료/분리출고음성안내), ALF 챗봇 답변 후 상담사 이관, 챗봇전환, 채팅+전화 동시진행
   - ③ 회수·수거·검수·시일소요 안내: 수거/회수/도착확인/품질/검수/문앞보관/반품·교환 시일 소요
   - ④ 사진·송장·자료 요청 회신: 채팅상담링크/사진요청·전달·첨부/위탁이미지/회신부탁/전달부탁/양식안내
   - ⑤ 전화주문·입금확인 정상 흐름: prev 또는 curr 전화주문·입금확인
5. A안 KPI 구조:
   - 부재/미응대/상담시간외/인입후끊김 재인입 (30분 연타 병합)
   - 응대 완료 후 실질 재인입 = 단순확인 약속(당사 미발신 배지) + 동일 채팅방 재오픈 + 순수 기타 응대후 재인입
"""

import re
import sqlite3
from datetime import datetime, timedelta
from collections import defaultdict, Counter

PARTNER_NAME_KEYWORDS = [
    "홈쇼핑", "온스타일", "gsshop", "gs샵", "ns홈쇼핑", "cj온스타일", "cj대한통운",
    "고객센터", "톡딜", "쿠팡", "11번가", "g마켓", "지마켓", "옥션", "티몬", "위메프",
    "오늘의집", "현대이지웰", "이지웰", "롯데", "신세계", "이마트", "ssg", "네이버",
    "카카오", "마켓컬리", "컬리", "배민", "알리", "택배", "기사", "대한통운", "한진",
    "로젠", "우체국", "물류", "제안", "업체", "(주)", "주식회사", "마케팅", "광고",
    "홍보", "거래처", "입점", "협력", "콜센터", "상담원", "유치원", "어린이집",
    "학교", "병원", "의원", "한의원", "약국", "교회", "시청", "구청", "복지관", "센터"
]
PARTNER_NUM_PREFIXES = ("+8215", "+8216", "+8218", "+8270", "+8280")

# 모든 키워드는 공백 제거 후(norm) 매칭하여 띄어쓰기 변형('채팅상담링크', '문앞보관부탁' 등) 100% 포착
WAIT_PROCESS_KW = [
    "수거", "회수", "도착시확인", "도착후확인", "품질", "검수", "연구소", "공장",
    "시일", "영업일", "소요", "반품접수", "교환접수", "재출고", "익일출고",
    "문앞보관", "포장후", "재포장완료", "포장완료", "택배사확인", "사고접수", "보상안내", "반품완료", "무료반품"
]

ORDER_PAYMENT_KW = [
    "입금확인", "입금안내", "가상계좌", "계좌번호", "무통장", "알리고", "입금자명"
]

INFO_PHOTO_PREV_KW = [
    "채팅상담링크", "링크문자발송", "사진요청", "사진전달", "사진첨부", "송장사진",
    "운송장사진", "위탁이미지", "확인후회신부탁", "회신부탁", "전달부탁", "전달요청",
    "보내주시면", "첨부부탁", "서류전달", "주문번호전달", "이미지전달", "캡처", "양식안내"
]
INFO_PHOTO_CURR_KW = [
    "사진전달", "사진첨부", "사진보냅", "서류보냈", "운송장사진", "송장사진", "캡처"
]
WORKFLOW_FORM_CURR_KW = [
    "알림폼작성", "입고알림폼", "폼작성", "양식작성", "신청서작성", "설문작성"
]

OUTBOUND_CALLBACK_CURR_KW = [
    "부재중이와", "부재중보고", "부재중전화", "부재내역", "부재보고",
    "전화왔길래", "전화와서", "전화주셔서", "전화하신거", "못받아서", "못받아",
    "연락왔", "연락와서", "연락주셔서",
    "문자보고", "알림톡보고"
]

BOT_IVR_PREV_KW = [
    "alf답변", "alf상담", "챗봇전환", "분리출고음성안내", "음성안내",
    "상담진행중", "콜인입", "유선인입"
]

# 정상 프로세스 제외 1-B: 일정/발송/시간 양해 안내 (단순확인 약속이 없는 순수 대기 안내)
WAIT_SCHEDULE_KW = [
    "시간양해", "순차발송", "순차출고", "일괄발송", "발송예정", "출고예정", "지급예정", "일괄지급"
]

SIMPLE_CALLBACK_KW = [
    "확인후연락", "확인후재연락", "확인후안내", "확인후재안내", "확인후문자",
    "확인예정", "재연락예정", "재안내예정", "다시연락", "추후안내", "추후연락",
    "확인해보고", "확인하고연락", "유관부서확인", "유관부서전달"
]


def _norm(text):
    return re.sub(r"\s+", "", (text or "")).lower()


def _normalize_channel(medium_name, medium_type, has_meet, handle_type):
    mn = (medium_name or "").strip().lower()
    mt = (medium_type or "").strip().lower()
    if mn in ("phonenumber", "phone_number", "phone") or mt in ("phonenumber", "phone_number", "phone") or has_meet:
        return "전화"
    if mn == "appnavertalk" or mt == "appnavertalk":
        return "네이버톡톡"
    if (handle_type or "").upper() == "AI":
        return "채팅(AI)"
    return "채팅"


def _channel_group(ch):
    if ch == "전화":
        return "전화"
    if ch == "네이버톡톡":
        return "네이버톡톡"
    return "채팅"


def _is_partner(num, name, tags):
    n_low = (name or "").strip().lower()
    t_str = (tags or "").strip()
    if any(k in n_low for k in PARTNER_NAME_KEYWORDS):
        return True
    if "마케팅문의" in t_str or "리셀러" in t_str:
        return True
    if num:
        if num.startswith(PARTNER_NUM_PREFIXES):
            return True
        if not num.startswith("+8210"):
            clean_name = (name or "").strip()
            if not clean_name or clean_name == num or clean_name.startswith("+82") or len(clean_name) >= 5:
                return True
    return False


def _mask_name(name):
    s = (name or "").strip()
    if not s or s.startswith("+82"):
        return s[:6] + "****" if s.startswith("+82") else (s or "-")
    if len(s) == 2:
        return s[0] + "*"
    if 3 <= len(s) <= 4:
        return s[0] + "*" * (len(s) - 2) + s[-1]
    return s


def _classify_pair(prev, curr, diff_hours=0.0, has_recent_missed_outbound=False):
    prev_n = _norm(f"{prev['action']} {prev['note']} {prev['desc']}")
    curr_issue_n = _norm(curr["issue"])
    curr_n = _norm(f"{curr['issue']} {curr['action']} {curr['note']} {curr['desc']}")
    prev_tags_n = _norm(prev["tags"])
    curr_tags_n = _norm(curr["tags"])

    # 0. 당사 발신 부재 회신 (prev~curr 사이 72h 내 당사 미응대 발신 OR 고객 문의에 '부재중/전화와서' 명시)
    if has_recent_missed_outbound or any(k in curr_issue_n for k in OUTBOUND_CALLBACK_CURR_KW):
        return "excluded_outbound_callback"

    # 1. 부재/미응대/인입후끊김/상담시간외 (prev 또는 curr 자체가 연결 실패/끊김인 경우)
    if (
        prev["is_missed"]
        or curr["is_missed"]
        or "인입후끊김" in prev_tags_n
        or "인입후끊김" in curr_tags_n
        or "부재" in prev_tags_n
        or "부재" in curr_tags_n
        or "상담시간외" in prev_tags_n
    ):
        return "missed_or_drop"

    # 2. IVR 자동안내 / ALF(AI 챗봇) 이관 / 채팅+전화 동시진행 (단일 세션 이관)
    if (
        "챗봇전환" in prev_tags_n
        or any(k in prev_n for k in BOT_IVR_PREV_KW)
        or "분리출고음성안내" in curr_n
        or (diff_hours <= 0.5 and ("유선재인입" in curr_n or prev_n == "상담종료"))
    ):
        return "excluded_bot_ivr"

    # 3. 정상 프로세스 제외 ①: 사진·송장·미확인 정보 요청 회신 & 워크플로우 정보수집 폼 제출
    if any(k in prev_n for k in INFO_PHOTO_PREV_KW):
        return "excluded_info_photo"
    if any(k in curr_n for k in WORKFLOW_FORM_CURR_KW) or prev_n == "테스트":
        return "excluded_info_photo"
    if diff_hours <= 24.0 and any(k in curr_n for k in INFO_PHOTO_CURR_KW):
        return "excluded_info_photo"

    # 4. 정상 프로세스 제외 ②: 회수·수거·검수·시일소요 안내
    if any(k in prev_n for k in WAIT_PROCESS_KW):
        return "excluded_wait_process"

    # 5. 정상 프로세스 제외 ③: 전화주문·입금확인 정상 흐름 (prev 또는 curr)
    if (
        "전화주문" in prev_tags_n
        or "전화주문" in curr_tags_n
        or any(k in prev_n for k in ORDER_PAYMENT_KW)
        or any(k in curr_n for k in ORDER_PAYMENT_KW)
    ):
        return "excluded_order_payment"

    # 6. ★ 핵심 하이라이트: 단순 확인 후 재안내 약속 재인입
    if any(k in prev_n for k in SIMPLE_CALLBACK_KW):
        return "simple_callback"

    # 6-2. 정상 프로세스 제외 ④: 시간 양해 / 순차·일괄 발송·출고 예정 안내 (단순확인 약속 없는 순수 대기)
    if any(k in prev_n for k in WAIT_SCHEDULE_KW):
        return "excluded_wait_process"

    # 7. ★ v4 심층 세분화: 모호한 '기타 응대후'를 3가지 명확한 성격으로 분리
    curr_is_claim = (
        curr["tag_a"] == "클레임(공통)"
        or (curr["tags"] and not curr["tags"].startswith("단순/") and not curr["tags"].startswith("콜/"))
    )
    if curr_is_claim:
        return "claim_escalation"

    same_topic = (
        "재통화" in curr_tags_n
        or (prev["tag_b"] and curr["tag_b"] and prev["tag_b"] == curr["tag_b"])
        or (prev["tags"] and curr["tags"] and prev["tags"] == curr["tags"])
    )
    if same_topic:
        return "same_topic_followup"

    # 직전과 중분류(tag_b)가 전혀 다르고, 클레임·재통화도 아닌 별개 주제 신규 문의
    if prev["tag_b"] and curr["tag_b"] and prev["tag_b"] != curr["tag_b"]:
        return "excluded_diff_topic"

    return "same_topic_followup"


def _parse_dt(ts):
    if not ts:
        return None
    s = str(ts).strip()
    for n, fmt in ((19, "%Y-%m-%d %H:%M:%S"), (19, "%Y-%m-%dT%H:%M:%S"), (16, "%Y-%m-%d %H:%M")):
        try:
            return datetime.strptime(s[:n], fmt)
        except Exception:
            continue
    return None


def compute_recontact_analytics(conn, min_date="2026-01-01"):
    cur = conn.cursor()

    uc_cols = {r[1] for r in cur.execute("PRAGMA table_info(userchat)").fetchall()}
    has_uid_col = "userId" in uc_cols
    has_reop_col = "reopened" in uc_cols

    uid_expr = "u.userId" if has_uid_col else "''"
    reop_expr = "COALESCE(u.reopened, 0)" if has_reop_col else "0"
    reop_cnt_expr = "COALESCE(u.reopenCount, 0)" if has_reop_col else "0"

    # 0-2. 담당자(manager) 이름 매핑 로드
    manager_map = {}
    try:
        for r in cur.execute("SELECT id, name FROM manager").fetchall():
            if r[0]:
                manager_map[str(r[0]).strip()] = (r[1] or "").strip()
    except Exception:
        pass

    # 1. standard_meet 인바운드 매핑
    cur.execute("""
        SELECT meet_key, user_chat_id, started_at, from_number, is_answered, is_missed,
               month, week, week_start_date
        FROM standard_meet
        WHERE is_inbound = 1 AND started_at >= ?
        ORDER BY started_at
    """, (min_date,))
    meet_by_uc = defaultdict(list)
    for r in cur.fetchall():
        m_obj = {
            "meet_key": r[0], "uc_id": r[1] or "", "started_at": r[2],
            "from_number": (r[3] or "").strip(), "is_answered": r[4] or 0,
            "is_missed": r[5] or 0, "month": r[6] or "", "week": r[7] or "",
            "week_start_date": r[8] or ""
        }
        if m_obj["uc_id"]:
            meet_by_uc[m_obj["uc_id"]].append(m_obj)

    # 1-2. standard_meet 아웃바운드 콜 로드 (당사 발신 콜백 연계 판별용)
    cur.execute("""
        SELECT user_chat_id, started_at, to_number, is_answered
        FROM standard_meet
        WHERE is_inbound = 0 AND started_at >= ?
        ORDER BY started_at
    """, (min_date,))
    raw_outbounds = []
    for r in cur.fetchall():
        odt = _parse_dt(r[1])
        if not odt:
            continue
        raw_outbounds.append({
            "uc_id": (r[0] or "").strip(),
            "dt": odt,
            "to_number": (r[2] or "").strip(),
            "is_answered": int(r[3] or 0),
        })

    # 1-3. userchat OUTBOUND 레코드 로드 (음성사서함 등으로 CTI상 answered=1이어도 태그/메모가 '부재/문자'인 아웃바운드 포착)
    cur.execute(f"""
        SELECT u.id, u.managedAt, {uid_expr} as user_id, u.tags, u.description
        FROM userchat u
        WHERE u.managedAt >= ?
          AND LOWER(COALESCE(u.direction, '')) = 'outbound'
        ORDER BY u.managedAt
    """, (min_date,))
    raw_uc_outbounds = []
    for r in cur.fetchall():
        odt = _parse_dt(r[1])
        if not odt:
            continue
        t_n = _norm(f"{r[3] or ''} {r[4] or ''}")
        is_missed_or_msg = any(k in t_n for k in ("부재", "문자", "회신요청", "통화가능", "연락안됨", "안받"))
        raw_uc_outbounds.append({
            "uc_id": (r[0] or "").strip(),
            "dt": odt,
            "user_id": (r[2] or "").strip(),
            "is_answered": 0 if is_missed_or_msg else 1,
        })

    # 2. userchat (인바운드 + description 조인) 로드
    cur.execute(f"""
        SELECT
            u.id, u.managedAt, u.name, u.tags, u.tag_a, u.tag_b, u.tag_c,
            u.direction, u.mediumName, u.mediumType, u.handle_type, u.description,
            u.month, u.week, u.week_start_date,
            {uid_expr} as user_id, {reop_expr} as reopened, {reop_cnt_expr} as reopen_cnt,
            d.customer_issue, d.cs_action, d.special_note, d.order_no,
            u.assigneeId
        FROM userchat u
        LEFT JOIN userchat_description d ON u.id = d.id
        WHERE u.managedAt >= ?
          AND LOWER(COALESCE(u.direction, 'inbound')) != 'outbound'
          AND COALESCE(u.tag_c, '') NOT IN ('테스트', '오발신')
        ORDER BY u.managedAt
    """, (min_date,))

    raw_events = []
    seen_uc_ids = set()
    phone_to_uid = {}
    uc_to_uid = {}

    for r in cur.fetchall():
        uc_id = r[0]
        seen_uc_ids.add(uc_id)
        dt = _parse_dt(r[1])
        if not dt:
            continue

        uid = (r[15] or "").strip()
        if uid:
            uc_to_uid[uc_id] = uid
        meets = meet_by_uc.get(uc_id, [])
        from_num = ""
        is_missed = False
        if meets:
            from_num = next((m["from_number"] for m in meets if m["from_number"]), "")
            is_missed = all(m["is_answered"] == 0 for m in meets)

        if uid and from_num:
            phone_to_uid[from_num] = uid

        ch_detail = _normalize_channel(r[8], r[9], bool(meets), r[10])
        ch_group = _channel_group(ch_detail)
        name = (r[2] or "").strip()
        tags = (r[3] or "").strip()
        partner_flag = _is_partner(from_num, name, tags)
        aid = str(r[22] or "").strip()
        agent_name = manager_map.get(aid, "") or ("AI(ALF)" if (r[10] or "").upper() == "AI" else ("미배정" if not aid else aid))

        raw_events.append({
            "id": uc_id,
            "dt": dt,
            "dt_str": dt.strftime("%Y-%m-%d %H:%M"),
            "month": r[12] or dt.strftime("%Y-%m"),
            "week": r[13] or "",
            "week_start": r[14] or "",
            "user_id": uid,
            "from_number": from_num,
            "order_no": (r[21] or "").strip(),
            "name": name,
            "agent": agent_name,
            "channel": ch_group,
            "channel_detail": ch_detail,
            "tags": tags,
            "tag_a": r[4] or "",
            "tag_b": r[5] or "",
            "tag_c": r[6] or "",
            "desc": r[11] or "",
            "issue": r[18] or "",
            "action": r[19] or "",
            "note": r[20] or "",
            "is_missed": is_missed,
            "reopened": int(r[16] or 0),
            "reopen_cnt": int(r[17] or 0),
            "is_partner": partner_flag,
        })

    # 3. userchat에 없는 독립 standard_meet 인바운드 콜도 추가
    for uc_id, m_list in meet_by_uc.items():
        if uc_id in seen_uc_ids:
            continue
        for m in m_list:
            dt = _parse_dt(m["started_at"])
            if not dt:
                continue
            from_num = m["from_number"]
            raw_events.append({
                "id": m["meet_key"],
                "dt": dt,
                "dt_str": dt.strftime("%Y-%m-%d %H:%M"),
                "month": m["month"] or dt.strftime("%Y-%m"),
                "week": m["week"] or "",
                "week_start": m["week_start_date"] or "",
                "user_id": phone_to_uid.get(from_num, ""),
                "from_number": from_num,
                "order_no": "",
                "name": from_num,
                "agent": "미응대",
                "channel": "전화",
                "channel_detail": "전화",
                "tags": "부재/미응대" if m["is_missed"] else "",
                "tag_a": "", "tag_b": "", "tag_c": "",
                "desc": "", "issue": "", "action": "", "note": "",
                "is_missed": bool(m["is_missed"] or not m["is_answered"]),
                "reopened": 0, "reopen_cnt": 0,
                "is_partner": _is_partner(from_num, "", ""),
            })

    # 3-2. 아웃바운드 콜 + userchat OUTBOUND를 cust_key로 인덱싱
    outbounds_by_cust = defaultdict(list)
    for ob in raw_outbounds:
        uid = uc_to_uid.get(ob["uc_id"], "") or phone_to_uid.get(ob["to_number"], "")
        if uid:
            ck = f"uid:{uid}"
        elif ob["to_number"]:
            ck = f"tel:{ob['to_number']}"
        else:
            continue
        outbounds_by_cust[ck].append(ob)
    for ob in raw_uc_outbounds:
        uid = ob["user_id"] or uc_to_uid.get(ob["uc_id"], "")
        if uid:
            outbounds_by_cust[f"uid:{uid}"].append(ob)

    # 4. 통합 고객키(cust_key) 생성 및 시간순 정렬
    by_cust = defaultdict(list)
    for ev in raw_events:
        if not ev["user_id"] and ev["from_number"] and ev["from_number"] in phone_to_uid:
            ev["user_id"] = phone_to_uid[ev["from_number"]]

        if ev["user_id"]:
            ev["cust_key"] = f"uid:{ev['user_id']}"
        elif ev["from_number"]:
            ev["cust_key"] = f"tel:{ev['from_number']}"
        elif ev["order_no"] and len(ev["order_no"]) >= 6:
            ev["cust_key"] = f"ord:{ev['order_no']}"
        else:
            ev["cust_key"] = ""

        if ev["cust_key"]:
            by_cust[ev["cust_key"]].append(ev)

    for k in by_cust:
        by_cust[k].sort(key=lambda x: x["dt"])

    def build_window_result(days):
        delta = timedelta(days=days)

        def empty_bucket():
            return {
                "total_inbound": 0,
                "customer_total": 0,
                "customer_identifiable": 0,
                "partner_total": 0,
                "partner_recontact": 0,
                "raw_recontact": 0,
                "excluded_wait_process": 0,
                "excluded_order_payment": 0,
                "excluded_info_photo": 0,
                "excluded_outbound_callback": 0,
                "excluded_bot_ivr": 0,
                "excluded_diff_topic": 0,
                "missed_or_drop": 0,
                "missed_burst_deduped": 0,
                "claim_escalation": 0,
                "simple_callback": 0,
                "simple_callback_no_ob": 0,
                "chat_reopen": 0,
                "same_topic_followup": 0,
                "other_answered": 0,
                "real_recontact": 0,
                "adj_total_recontact": 0,
                "reopened_chats": 0,
            }

        overall = empty_bucket()
        by_month = defaultdict(empty_bucket)
        by_week = defaultdict(empty_bucket)
        by_channel = defaultdict(empty_bucket)

        transitions_real = Counter()
        transitions_all = Counter()
        top_tags_real = Counter()
        top_tags_simple = Counter()
        partner_names = Counter()
        cases_list = []

        # 전체 모수 집계 + 동일 채팅방 재오픈(reopened=1) 정식 포함
        for ev in raw_events:
            m = ev["month"]
            w = ev["week"]
            ch = ev["channel"]
            targets = [overall, by_month[m], by_channel[ch]]
            if w:
                targets.append(by_week[w])
            for b in targets:
                b["total_inbound"] += 1
                if ev["is_partner"]:
                    b["partner_total"] += 1
                else:
                    b["customer_total"] += 1
                    if ev["cust_key"]:
                        b["customer_identifiable"] += 1
                    if ev["reopened"]:
                        b["reopened_chats"] += 1

            # 동일 채팅방 재오픈(reopened=1): 상담사 내부대화/메모 추가 재오픈이 혼재하므로 핵심 KPI 제외, 참고용 별도 기록
            if not ev["is_partner"] and ev["reopened"] == 1 and ch != "전화":
                text_n = _norm(f"{ev['action']} {ev['note']} {ev['desc']}")
                is_wait = any(k in text_n for k in WAIT_PROCESS_KW) or any(k in text_n for k in WAIT_SCHEDULE_KW)
                is_pay = "전화주문" in ev["tags"] or any(k in text_n for k in ORDER_PAYMENT_KW)
                is_info = any(k in text_n for k in INFO_PHOTO_PREV_KW) or any(k in text_n for k in INFO_PHOTO_CURR_KW)
                if not is_wait and not is_pay and not is_info:
                    for b in targets:
                        b["chat_reopen"] += 1
                    cases_list.append({
                        "dt": ev["dt_str"],
                        "month": m,
                        "week": w,
                        "hours": 0.0,
                        "category": "chat_reopen",
                        "customer": _mask_name(ev["name"]),
                        "customer_full": (ev["name"] or "-"),
                        "prev_id": ev["id"],
                        "curr_id": ev["id"],
                        "prev_agent": ev["agent"],
                        "curr_agent": ev["agent"],
                        "prev_channel": ch,
                        "curr_channel": f"{ch}(재오픈)",
                        "cross_channel": False,
                        "outbound_attempted": False,
                        "prev_dt": ev["dt_str"],
                        "prev_tags": ev["tags"][:80],
                        "curr_tags": f"재오픈 {max(ev['reopen_cnt'], 1)}회 (참고/KPI제외)",
                        "prev_action": (ev["action"] or ev["desc"])[:260],
                        "curr_issue": (ev["issue"] or ev["desc"])[:260],
                    })

        # 신규 이벤트 간 재인입 판정
        for cust_key, evs in by_cust.items():
            cust_outbounds = outbounds_by_cust.get(cust_key, [])
            last_missed_burst_dt = None

            for i in range(1, len(evs)):
                prev, curr = evs[i - 1], evs[i]
                diff = curr["dt"] - prev["dt"]
                if diff > delta:
                    last_missed_burst_dt = None
                    continue

                diff_hours = diff.total_seconds() / 3600.0
                m = curr["month"]
                w = curr["week"]
                ch = curr["channel"]
                targets = [overall, by_month[m], by_channel[ch]]
                if w:
                    targets.append(by_week[w])

                if curr["is_partner"] or prev["is_partner"]:
                    for b in targets:
                        b["partner_recontact"] += 1
                    partner_names[curr["name"] or curr["from_number"] or "기타제휴사"] += 1
                    continue

                # 아웃바운드 콜백 연계 판별 (prev~curr 사이 72시간 이내 당사 미응대 발신 존재 여부)
                ob_between = [ob for ob in cust_outbounds if prev["dt"] < ob["dt"] < curr["dt"]]
                outbound_attempted = len(ob_between) > 0
                has_recent_missed_outbound = any(
                    ob["is_answered"] == 0 and 0 < (curr["dt"] - ob["dt"]).total_seconds() <= 72 * 3600
                    for ob in ob_between
                )

                cat = _classify_pair(prev, curr, diff_hours=diff_hours, has_recent_missed_outbound=has_recent_missed_outbound)

                # 30분 이내 동일 고객 부재 연타 병합
                if cat == "missed_or_drop":
                    if last_missed_burst_dt is not None and (curr["dt"] - last_missed_burst_dt).total_seconds() <= 1800:
                        for b in targets:
                            b["missed_burst_deduped"] += 1
                        last_missed_burst_dt = curr["dt"]
                        continue
                    last_missed_burst_dt = curr["dt"]
                else:
                    last_missed_burst_dt = None

                for b in targets:
                    b["raw_recontact"] += 1
                    if cat == "excluded_wait_process":
                        b["excluded_wait_process"] += 1
                    elif cat == "excluded_order_payment":
                        b["excluded_order_payment"] += 1
                    elif cat == "excluded_info_photo":
                        b["excluded_info_photo"] += 1
                    elif cat == "excluded_outbound_callback":
                        b["excluded_outbound_callback"] += 1
                    elif cat == "excluded_bot_ivr":
                        b["excluded_bot_ivr"] += 1
                    elif cat == "excluded_diff_topic":
                        b["excluded_diff_topic"] += 1
                    elif cat == "missed_or_drop":
                        b["missed_or_drop"] += 1
                        b["adj_total_recontact"] += 1
                    elif cat == "claim_escalation":
                        b["claim_escalation"] += 1
                        b["real_recontact"] += 1
                        b["adj_total_recontact"] += 1
                    elif cat == "simple_callback":
                        b["simple_callback"] += 1
                        if not outbound_attempted:
                            b["simple_callback_no_ob"] += 1
                        b["real_recontact"] += 1
                        b["adj_total_recontact"] += 1
                    elif cat == "same_topic_followup":
                        b["same_topic_followup"] += 1
                        b["other_answered"] += 1
                        b["real_recontact"] += 1
                        b["adj_total_recontact"] += 1
                    elif cat == "other_answered":
                        b["other_answered"] += 1
                        b["real_recontact"] += 1
                        b["adj_total_recontact"] += 1

                if cat in ("missed_or_drop", "claim_escalation", "simple_callback", "same_topic_followup", "other_answered"):
                    trans_key = f"{prev['channel']} → {curr['channel']}"
                    transitions_all[trans_key] += 1

                if cat in ("claim_escalation", "simple_callback", "same_topic_followup", "other_answered"):
                    trans_key = f"{prev['channel']} → {curr['channel']}"
                    transitions_real[trans_key] += 1
                    tag_label = prev["tags"] or curr["tags"] or "미분류"
                    top_tags_real[tag_label] += 1
                    if cat == "simple_callback":
                        top_tags_simple[tag_label] += 1

                cases_list.append({
                    "dt": curr["dt_str"],
                    "month": m,
                    "week": w,
                    "hours": round(diff_hours, 1),
                    "category": cat,
                    "customer": _mask_name(curr["name"] or prev["name"]),
                    "customer_full": (curr["name"] or prev["name"] or "-"),
                    "prev_id": prev["id"],
                    "curr_id": curr["id"],
                    "prev_agent": prev["agent"],
                    "curr_agent": curr["agent"],
                    "prev_channel": prev["channel"],
                    "curr_channel": curr["channel"],
                    "cross_channel": prev["channel"] != curr["channel"],
                    "outbound_attempted": outbound_attempted,
                    "prev_dt": prev["dt_str"],
                    "prev_tags": prev["tags"][:80],
                    "curr_tags": curr["tags"][:80],
                    "prev_action": (prev["action"] or prev["desc"])[:260],
                    "curr_issue": (curr["issue"] or curr["desc"])[:260],
                })

        def finalize_bucket(b):
            denom = b["customer_identifiable"] if b["customer_identifiable"] > 0 else b["customer_total"]
            b["coverage_pct"] = round(b["customer_identifiable"] / b["customer_total"] * 100, 1) if b["customer_total"] > 0 else 0.0
            b["raw_rate"] = round(b["raw_recontact"] / denom * 100, 2) if denom > 0 else 0.0
            b["excluded_total"] = (
                b["excluded_wait_process"]
                + b["excluded_order_payment"]
                + b["excluded_info_photo"]
                + b["excluded_outbound_callback"]
                + b["excluded_bot_ivr"]
                + b["excluded_diff_topic"]
            )
            b["excluded_rate"] = round(b["excluded_total"] / denom * 100, 2) if denom > 0 else 0.0
            b["missed_rate"] = round(b["missed_or_drop"] / denom * 100, 2) if denom > 0 else 0.0
            b["real_rate"] = round(b["real_recontact"] / denom * 100, 2) if denom > 0 else 0.0
            b["claim_escalation_rate"] = round(b["claim_escalation"] / denom * 100, 2) if denom > 0 else 0.0
            b["simple_callback_rate"] = round(b["simple_callback"] / denom * 100, 2) if denom > 0 else 0.0
            b["chat_reopen_rate"] = round(b["chat_reopen"] / denom * 100, 2) if denom > 0 else 0.0
            b["same_topic_followup_rate"] = round(b["same_topic_followup"] / denom * 100, 2) if denom > 0 else 0.0
            b["other_answered_rate"] = round(b["other_answered"] / denom * 100, 2) if denom > 0 else 0.0
            b["adj_total_rate"] = round(b["adj_total_recontact"] / denom * 100, 2) if denom > 0 else 0.0
            b["partner_recontact_rate"] = round(b["partner_recontact"] / b["partner_total"] * 100, 2) if b["partner_total"] > 0 else 0.0
            return b

        finalize_bucket(overall)
        by_month_sorted = {k: finalize_bucket(by_month[k]) for k in sorted(by_month.keys())}
        by_week_sorted = {k: finalize_bucket(by_week[k]) for k in sorted(by_week.keys())}
        by_channel_out = {k: finalize_bucket(by_channel[k]) for k in ["전화", "채팅", "네이버톡톡"] if k in by_channel}

        # 우선 케이스(클레임심화 + 단순확인 약속 + 동일창 재오픈 + 동일주제 추가문의) 전부 포함 + 기타 카테고리 최근 350건
        cases_list.sort(key=lambda x: x["dt"], reverse=True)
        priority_cats = ("claim_escalation", "simple_callback", "chat_reopen", "same_topic_followup", "other_answered")
        priority_cases = [c for c in cases_list if c["category"] in priority_cats]
        other_cases = [c for c in cases_list if c["category"] not in priority_cats][:350]
        merged_cases = sorted(priority_cases + other_cases, key=lambda x: x["dt"], reverse=True)

        return {
            "window_days": days,
            "summary": overall,
            "by_month": by_month_sorted,
            "by_week": by_week_sorted,
            "by_channel": by_channel_out,
            "transitions_real": [{"pair": k, "count": v} for k, v in transitions_real.most_common(12)],
            "transitions_all": [{"pair": k, "count": v} for k, v in transitions_all.most_common(12)],
            "top_tags_real": [{"tag": k, "count": v} for k, v in top_tags_real.most_common(15)],
            "top_tags_simple": [{"tag": k, "count": v} for k, v in top_tags_simple.most_common(10)],
            "top_partners": [{"name": k, "count": v} for k, v in partner_names.most_common(15)],
            "cases": merged_cases,
        }

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "min_date": min_date,
        "criteria": {
            "channels": ["전화", "채팅", "네이버톡톡"],
            "partner_policy": "KPI 모수/재인입 제외, 건수 별도 표시",
            "excluded_processes": [
                "당사 발신 부재 회신 (72h 내 미응대 발신 또는 '부재중/전화와서' 회신)",
                "IVR 자동안내 / ALF(AI 챗봇) 상담사 이관 / 채팅·전화 동시진행",
                "사진·송장·자료 요청 회신 (공백 무시 정규화)",
                "회수·수거·검수·시일소요 안내",
                "전화주문·입금확인 정상 흐름",
            ],
            "kpi_structure": "A안 v3 MECE (부재 30분 연타 병합 + 실질 재인입 = 단순확인 약속 + 동일창 재오픈 + 순수 기타)",
        },
        "windows": {
            "7d": build_window_result(7),
            "3d": build_window_result(3),
        },
    }


if __name__ == "__main__":
    import sys
    if sys.stdout.encoding != "utf-8":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    db_path = r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db"
    conn = sqlite3.connect(db_path)
    res = compute_recontact_analytics(conn, min_date="2026-01-01")
    conn.close()

    for wk in ("7d", "3d"):
        w = res["windows"][wk]
        s = w["summary"]
        print(f"\n==================== [{wk} 기준 | v3 MECE 정밀 분류 (2026년)] ====================")
        print(f"전체 인바운드: {s['total_inbound']:,}건 | 일반고객: {s['customer_total']:,}건 (식별: {s['coverage_pct']}%) | 제휴사: {s['partner_total']:,}건")
        print(f"  [제휴사/택배/업체 재인입 (별도표시)]: {s['partner_recontact']:,}건 ({s['partner_recontact_rate']}%)")
        print(f"  [제외 합계]: {s['excluded_total']:,}건 ({s['excluded_rate']}%)")
        print(f"     ├─ 당사발신 부재회신 (72h+텍스트): {s['excluded_outbound_callback']:,}건")
        print(f"     ├─ IVR·ALF(AI) 이관/동시진행:     {s['excluded_bot_ivr']:,}건")
        print(f"     ├─ 사진·송장·정보요청 회신:       {s['excluded_info_photo']:,}건")
        print(f"     ├─ 회수·수거·시일소요 안내:       {s['excluded_wait_process']:,}건")
        print(f"     ├─ 전화주문·입금확인 정상흐름:    {s['excluded_order_payment']:,}건")
        print(f"     └─ 별개 주제 신규문의(참고제외):  {s['excluded_diff_topic']:,}건")
        print(f"  ★ 부재/미응대/끊김/시간외 재인입 (30분 연타 병합): {s['missed_or_drop']:,}건 ({s['missed_rate']}%) [연타 제거: {s['missed_burst_deduped']:,}건]")
        print(f"  ★ 응대 완료 후 실질 재인입: {s['real_recontact']:,}건 ({s['real_rate']}%)")
        print(f"     ├─ 🚨 클레임·이슈 심화:         {s['claim_escalation']:,}건 ({s['claim_escalation_rate']}%)")
        print(f"     ├─ ★ 단순 확인 후 재안내 약속:  {s['simple_callback']:,}건 ({s['simple_callback_rate']}%) [당사 미발신: {s['simple_callback_no_ob']:,}건]")
        print(f"     ├─ 💬 동일 채팅방 재오픈:       {s['chat_reopen']:,}건 ({s['chat_reopen_rate']}%)")
        print(f"     └─ 🔁 동일 주제 추가·재문의:    {s['same_topic_followup']:,}건 ({s['same_topic_followup_rate']}%)")
        print(f"  ★ 조정 전체 재인입 (부재+실질): {s['adj_total_recontact']:,}건 ({s['adj_total_rate']}%)")
        print("  [채널별 실질 재인입율]:", {k: f"{v['real_recontact']}/{v['customer_identifiable']} ({v['real_rate']}%)" for k, v in w["by_channel"].items()})
        print("  [채널 전환 TOP 6 (실질)]:", [(x["pair"], x["count"]) for x in w["transitions_real"][:6]])
