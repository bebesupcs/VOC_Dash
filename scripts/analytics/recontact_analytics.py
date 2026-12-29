# -*- coding: utf-8 -*-
"""
recontact_analytics.py
베베숲 CX팀 옴니채널(전화 + 채팅 + 네이버톡톡) 재인입율 분석 엔진 (최종 확정 v5)

[최종 확정 KPI 구조 — 2단 구조 (고객 체감 기준선 + 팀 액션 3축)]
1. 분석 윈도우: 7일 이내 (기본 KPI) / 3일(72시간) 이내 (보조 필터)
2. 고객 체감 전체 재인입율 (North Star):
   - 제휴사·택배·업체를 제외한 순수 일반 고객 중 기간 내 2회 이상 연락한 전체 비중 (30분 연타만 병합)
3. 팀 액션 3축 (핵심 관리 KPI):
   - 축 1. 🎯 응대 후 실질 재인입 (FCR 미종결):
       ├─ 🔴 클레임 재인입 (real_claim): 직전 또는 재인입 중 하나라도 클레임 태그
       └─ 🔵 단순 문의 재인입 (real_simple): 직전·재인입 모두 단순 문의 태그
       (※ '확인 후 연락 약속' 여부는 별도 분류가 아닌 is_callback_promise 플래그로 직교 관리)
   - 축 2. 📞 부재·시간외 재인입 (missed_or_drop): 연결 실패·끊김·상담시간외 (30분 연타 1회 병합)
   - 축 3. 🤖 AI(ALF)·IVR 이관 (bot_ivr_handoff): 챗봇·IVR 자동안내 후 상담사 이관 및 동시진행
4. 제외 기준 (딱 3줄):
   - ① 외부 파트너: 제휴사·오픈마켓·택배사 (건수 별도 표기)
   - ② 정상 진행 왕복: 회수·시일/시간양해, 사진·자료·워크플로우폼, 전화주문·입금, 당사발신 부재회신(OUTBOUND 포함)
   - ③ 별개 주제 신규문의 (중분류 상이 & 비클레임/비재통화) 및 상담사 내부 재오픈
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

# 공백 제거 정규화 매칭 키워드
WAIT_PROCESS_KW = [
    "수거", "회수", "도착시확인", "도착후확인", "품질", "검수", "연구소", "공장",
    "시일", "영업일", "소요", "반품접수", "교환접수", "재출고", "익일출고",
    "문앞보관", "포장후", "재포장완료", "포장완료", "택배사확인", "사고접수",
    "보상안내", "반품완료", "무료반품"
]
WAIT_SCHEDULE_KW = [
    "시간양해", "순차발송", "순차출고", "일괄발송", "발송예정", "출고예정", "지급예정", "일괄지급"
]
ORDER_PAYMENT_KW = [
    "입금확인", "입금안내", "입금했", "입금완료", "입금부탁", "입금요청", "입금가능",
    "송금", "이체했", "이체완료", "결제완료했", "전화주문",
    "가상계좌", "계좌번호", "무통장", "알리고", "입금자명"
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
    "연락왔", "연락와서", "연락주셔서", "문자보고", "알림톡보고"
]
BOT_IVR_PREV_KW = [
    "alf답변", "alf상담", "챗봇전환", "분리출고음성안내", "음성안내",
    "상담진행중", "콜인입", "유선인입"
]
SIMPLE_CALLBACK_KW = [
    "확인후연락", "확인후재연락", "확인후안내", "확인후재안내", "확인후문자",
    "확인예정", "재연락예정", "재안내예정", "다시연락", "추후안내", "추후연락",
    "확인해보고", "확인하고연락", "유관부서확인", "유관부서전달"
]
POLITE_CLOSING_ONLY = {
    "감사", "감사합니다", "네감사합니다", "네감사해요", "감사해요", "고맙습니다", "고마워요",
    "알겠습니다", "네알겠습니다", "기다려보겠습니다", "답변스티커전송", "스티커전송",
    "수고하세요", "네", "넵", "네네", "확인했습니다", "확인하였습니다"
}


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


def _is_claim_event(ev):
    t = (ev.get("tags") or "").strip()
    ta = (ev.get("tag_a") or "").strip()
    if ta == "클레임(공통)":
        return True
    if t and not t.startswith("단순/") and not t.startswith("콜/") and t != "부재/미응대":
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


def _topic_family(ev):
    """동일 사유 여부 판정을 위한 주제군(배송/제품/구매·이벤트/기타) 정규화"""
    t = f"{ev.get('tag_a', '')} {ev.get('tag_b', '')} {ev.get('tag_c', '')} {ev.get('tags', '')}"
    if any(k in t for k in ("배송", "파손", "반송", "미수취", "부분수령", "주문자", "주문정보", "오배송", "누락", "지연")):
        return "delivery"
    if any(k in t for k in ("물티슈", "패밀리", "스킨케어", "헬로", "홈", "제품", "이취", "이물", "보푸라기", "원단", "피부", "발진", "제조일", "성분", "포장", "용액", "캡")):
        return "product"
    if any(k in t for k in ("이벤트", "행사", "마음박스", "세팅오류", "휴먼에러", "구매", "취소", "교환", "반품", "입고", "대량", "특판")):
        return "order_event"
    return "other"


def _classify_pair(prev, curr, diff_hours=0.0, has_recent_missed_outbound=False):
    """
    Returns (category, exclude_reason, is_callback_promise)
    category in:
      - 'real_claim'      (🔴 클레임 재인입)
      - 'real_simple'     (🔵 단순 문의 재인입)
      - 'missed_or_drop'  (📞 부재·시간외 재인입)
      - 'bot_ivr_handoff' (🤖 AI·IVR 이관)
      - 'excluded_normal' (🚫 정상 진행 제외)
    """
    prev_n = _norm(f"{prev['action']} {prev['note']} {prev['desc']}")
    curr_issue_n = _norm(curr["issue"])
    curr_n = _norm(f"{curr['issue']} {curr['action']} {curr['note']} {curr['desc']}")
    prev_tags_n = _norm(prev["tags"])
    curr_tags_n = _norm(curr["tags"])

    # 0. 당사 발신 부재 회신 (72h 내 당사 미응대/문자 발신 OR 고객 문의에 '부재중/전화와서/못받아서' 명시)
    if has_recent_missed_outbound or any(k in curr_issue_n for k in OUTBOUND_CALLBACK_CURR_KW):
        return "excluded_normal", "당사발신 부재회신", False

    # 1. 부재/미응대/인입후끊김/상담시간외
    if (
        prev["is_missed"]
        or curr["is_missed"]
        or "인입후끊김" in prev_tags_n
        or "인입후끊김" in curr_tags_n
        or "부재" in prev_tags_n
        or "부재" in curr_tags_n
        or "상담시간외" in prev_tags_n
    ):
        return "missed_or_drop", "", False

    # 2. 🤖 AI(ALF)·IVR 이관 / 채팅+전화 동시진행
    if (
        "챗봇전환" in prev_tags_n
        or any(k in prev_n for k in BOT_IVR_PREV_KW)
        or "분리출고음성안내" in curr_n
        or curr_issue_n in ("유선상담완료", "유선안내완료", "유선상담진행")
        or (diff_hours <= 0.5 and ("유선재인입" in curr_n or prev_n in ("상담종료", "유선상담완료", "유선안내완료", "유선안내", "유선상담진행")))
    ):
        return "bot_ivr_handoff", "", False

    # 2-2. 단순 감사·스티커 종결 응답 & 0.0h 빈 중복 로그 (문장부호 !~.^ 등 제거 후 비교)
    curr_issue_clean = re.sub(r"[!?.~^ㅎㅋ♥❤️😊🙏]+", "", curr_issue_n)
    if curr_issue_n in POLITE_CLOSING_ONLY or (curr_issue_clean and curr_issue_clean in POLITE_CLOSING_ONLY):
        return "excluded_normal", "단순 감사·종결 응답", False
    if diff_hours <= 0.05 and not prev_tags_n and not curr_tags_n and not prev_n and not curr_n:
        return "excluded_normal", "시스템 중복 로그", False

    # 3. 정상 진행 제외 ①: 사진·송장·자료 요청 회신 & 워크플로우 정보수집 폼
    if any(k in prev_n for k in INFO_PHOTO_PREV_KW):
        return "excluded_normal", "사진·자료 요청", False
    if any(k in curr_n for k in WORKFLOW_FORM_CURR_KW) or prev_n == "테스트":
        return "excluded_normal", "워크플로우 폼 제출", False
    if diff_hours <= 24.0 and any(k in curr_n for k in INFO_PHOTO_CURR_KW):
        return "excluded_normal", "사진·자료 회신", False

    # 4. 정상 진행 제외 ②: 회수·수거·검수·시일소요 안내
    if any(k in prev_n for k in WAIT_PROCESS_KW):
        return "excluded_normal", "회수·검수·시일소요", False

    # 5. 정상 진행 제외 ③: 전화주문·입금확인 정상 흐름
    if (
        "전화주문" in prev_tags_n
        or "전화주문" in curr_tags_n
        or any(k in prev_n for k in ORDER_PAYMENT_KW)
        or any(k in curr_n for k in ORDER_PAYMENT_KW)
    ):
        return "excluded_normal", "전화주문·입금확인", False

    # 확인 후 연락 약속 여부 (직교 플래그)
    is_cb_promise = any(k in prev_n for k in SIMPLE_CALLBACK_KW)

    # 6. 정상 진행 제외 ④: 단순확인 약속 없는 순수 일정/시간 양해 대기 안내
    if not is_cb_promise and any(k in prev_n for k in WAIT_SCHEDULE_KW):
        return "excluded_normal", "일정·시간 양해 안내", False

    # 7. ★ 핵심 실질 재인입 ('동일 사유' 기준): 하나라도 클레임이면 클레임, 둘 다 단순이면 단순!
    either_claim = _is_claim_event(prev) or _is_claim_event(curr)
    if either_claim:
        # 한쪽만 클레임이고 curr가 재통화/콜백약속도 아니며 주제군(배송/제품/구매·이벤트)이 완전히 다르면 별개 신규문의로 제외
        if (
            not is_cb_promise
            and "재통화" not in curr_tags_n
            and "재통화" not in prev_tags_n
            and not (_is_claim_event(prev) and _is_claim_event(curr))
        ):
            pf = _topic_family(prev)
            cf = _topic_family(curr)
            if pf != "other" and cf != "other" and pf != cf:
                return "excluded_normal", "별개 주제 신규문의", False
        return "real_claim", "", is_cb_promise

    # 8. 둘 다 단순일 때, 중분류(tag_b)가 전혀 다르고 재통화/콜백약속도 아니면 별개 주제 신규문의로 제외
    if (
        not is_cb_promise
        and "재통화" not in curr_tags_n
        and prev["tag_b"]
        and curr["tag_b"]
        and prev["tag_b"] != curr["tag_b"]
    ):
        return "excluded_normal", "별개 주제 신규문의", False

    return "real_simple", "", is_cb_promise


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

    # 담당자(manager) 이름 매핑
    manager_map = {}
    try:
        for r in cur.execute("SELECT id, name FROM manager").fetchall():
            if r[0]:
                manager_map[str(r[0]).strip()] = (r[1] or "").strip()
    except Exception:
        pass

    # 1. standard_meet 인바운드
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

    # 1-2. standard_meet 아웃바운드 콜 (user_chat_id별 발신 여부도 함께 매핑)
    cur.execute("""
        SELECT user_chat_id, started_at, to_number, is_answered
        FROM standard_meet
        WHERE is_inbound = 0 AND started_at >= ?
        ORDER BY started_at
    """, (min_date,))
    raw_outbounds = []
    outbound_only_uc_ids = set()
    for r in cur.fetchall():
        odt = _parse_dt(r[1])
        if not odt:
            continue
        uc_id = (r[0] or "").strip()
        if uc_id and uc_id not in meet_by_uc:
            outbound_only_uc_ids.add(uc_id)
        raw_outbounds.append({
            "uc_id": uc_id,
            "dt": odt,
            "to_number": (r[2] or "").strip(),
            "is_answered": int(r[3] or 0),
        })

    # 1-3. userchat OUTBOUND (음성사서함/문자 부재 발신 포착)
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

    # 2. userchat 인바운드
    cur.execute(f"""
        SELECT
            u.id, u.managedAt, u.name, u.tags, u.tag_a, u.tag_b, u.tag_c,
            u.direction, u.mediumName, u.mediumType, u.handle_type, u.description,
            u.month, u.week, u.week_start_date,
            {uid_expr} as user_id, {reop_expr} as reopened, {reop_cnt_expr} as reopen_cnt,
            d.customer_issue, d.cs_action, d.special_note, d.order_no,
            u.assigneeId, u.__source_file
        FROM userchat u
        LEFT JOIN userchat_description d ON u.id = d.id
        WHERE u.managedAt >= ?
          AND LOWER(COALESCE(u.direction, 'inbound')) != 'outbound'
          AND COALESCE(u.tag_c, '') NOT IN ('테스트', '오발신')
        ORDER BY u.managedAt
    """, (min_date,))

    API_OUTBOUND_TEXT_KW = (
        "안내차연락", "확인차연락", "안내차전화", "확인차전화", "품질안내차",
        "발송안내차", "수거안내차", "부재/문자", "연락드렸", "재안내차연락"
    )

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

        mn_low = (r[8] or "").strip().lower()
        mt_low = (r[9] or "").strip().lower()
        is_phone_uc = mn_low in ("phonenumber", "phone_number", "phone") or mt_low in ("phonenumber", "phone_number", "phone")
        # 기존 채팅/전화 외 채널톡 신규 연동 외부몰(게시판)은 재인입 모수에서 제외
        if not is_phone_uc and mn_low not in ("", "native", "appnavertalk", "appkakao"):
            continue
        src_file = str(r[23] or "")

        # ★ direction 누락/오적재 보정 (API 소스 또는 2025년 구버전 엑셀처럼 direction이 공란인 경우에만 적용! 2026년 엑셀 명시적 INBOUND는 유지):
        # 1) 전화 건인데 standard_meet에 발신(is_inbound=0)만 있고 수신이 없는 경우 -> OUTBOUND로 재분류
        # 2) standard_meet 미적재 건 중 메모가 명백한 당사 발신('안내차연락' 등)인 경우 -> OUTBOUND로 재분류
        raw_dir = (r[7] or "").strip().lower()
        is_unreliable_dir = src_file.startswith("API:") or (raw_dir == "")
        is_reclassified_outbound = False
        if is_phone_uc and is_unreliable_dir:
            if uc_id in outbound_only_uc_ids:
                is_reclassified_outbound = True
            elif uc_id not in meet_by_uc:
                desc_n = _norm(f"{r[18] or ''} {r[19] or ''} {r[11] or ''}")
                if any(k in desc_n for k in API_OUTBOUND_TEXT_KW):
                    is_reclassified_outbound = True

        if is_reclassified_outbound:
            t_n = _norm(f"{r[3] or ''} {r[11] or ''}")
            is_missed_or_msg = any(k in t_n for k in ("부재", "문자", "회신요청", "통화가능", "연락안됨", "안받"))
            raw_uc_outbounds.append({
                "uc_id": uc_id,
                "dt": dt,
                "user_id": uid,
                "is_answered": 0 if is_missed_or_msg else 1,
            })
            continue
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

        m_str = r[12] or dt.strftime("%Y-%m")
        yr_str = m_str[:4]
        wk_raw = (r[13] or "").strip()
        wk_full = f"{yr_str}-{wk_raw}" if (wk_raw and not wk_raw.startswith("20")) else wk_raw

        raw_events.append({
            "id": uc_id,
            "dt": dt,
            "dt_str": dt.strftime("%Y-%m-%d %H:%M"),
            "year": yr_str,
            "month": m_str,
            "week": wk_full,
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

    # 3. userchat에 없는 독립 standard_meet 인바운드 콜
    for uc_id, m_list in meet_by_uc.items():
        if uc_id in seen_uc_ids:
            continue
        for m in m_list:
            dt = _parse_dt(m["started_at"])
            if not dt:
                continue
            from_num = m["from_number"]
            m_str = m["month"] or dt.strftime("%Y-%m")
            yr_str = m_str[:4]
            wk_raw = (m["week"] or "").strip()
            wk_full = f"{yr_str}-{wk_raw}" if (wk_raw and not wk_raw.startswith("20")) else wk_raw
            raw_events.append({
                "id": m["meet_key"],
                "dt": dt,
                "dt_str": dt.strftime("%Y-%m-%d %H:%M"),
                "year": yr_str,
                "month": m_str,
                "week": wk_full,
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

    # 3-2. 아웃바운드 인덱싱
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

    # 4. 통합 고객키 정렬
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
                # North Star: 고객 체감 전체 재인입 (30분 연타만 제거)
                "perceived_recontact": 0,
                # 팀 액션 3축
                "real_recontact": 0,       # real_claim + real_simple
                "real_claim": 0,           # 🔴 클레임 재인입
                "real_simple": 0,          # 🔵 단순 문의 재인입
                "callback_promise": 0,     # 확인 후 연락 약속 (직교 카운트)
                "callback_no_ob": 0,       # 이 중 당사 미발신(콜백 지연)
                "missed_or_drop": 0,       # 📞 부재·시간외 재인입
                "missed_burst_deduped": 0, # 30분 연타 병합 제거 건수
                "bot_ivr_handoff": 0,      # 🤖 AI·IVR 이관
                # 정상 진행 제외 합계
                "excluded_normal": 0,
            }

        overall = empty_bucket()
        by_year = defaultdict(empty_bucket)
        by_month = defaultdict(empty_bucket)
        by_week = defaultdict(empty_bucket)
        by_channel = defaultdict(empty_bucket)
        by_year_channel = defaultdict(lambda: defaultdict(empty_bucket))
        by_month_channel = defaultdict(lambda: defaultdict(empty_bucket))
        by_week_channel = defaultdict(lambda: defaultdict(empty_bucket))

        transitions_real = Counter()
        top_tags_real = Counter()
        partner_names = Counter()
        partners_by_year = defaultdict(Counter)
        partners_by_month = defaultdict(Counter)
        partners_by_week = defaultdict(Counter)
        exclude_reasons = Counter()
        cases_list = []

        # 전체 모수 집계
        for ev in raw_events:
            y = ev["year"]
            m = ev["month"]
            w = ev["week"]
            ch = ev["channel"]
            targets = [overall, by_year[y], by_month[m], by_channel[ch], by_year_channel[y][ch], by_month_channel[m][ch]]
            if w:
                targets.append(by_week[w])
                targets.append(by_week_channel[w][ch])
            for b in targets:
                b["total_inbound"] += 1
                if ev["is_partner"]:
                    b["partner_total"] += 1
                else:
                    b["customer_total"] += 1
                    if ev["cust_key"]:
                        b["customer_identifiable"] += 1

        # 재인입 판정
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
                y = curr["year"]
                m = curr["month"]
                w = curr["week"]
                ch = curr["channel"]
                targets = [overall, by_year[y], by_month[m], by_channel[ch], by_year_channel[y][ch], by_month_channel[m][ch]]
                if w:
                    targets.append(by_week[w])
                    targets.append(by_week_channel[w][ch])

                if curr["is_partner"] or prev["is_partner"]:
                    for b in targets:
                        b["partner_recontact"] += 1
                    p_name = curr["name"] or curr["from_number"] or "기타제휴사"
                    partner_names[p_name] += 1
                    partners_by_year[y][p_name] += 1
                    partners_by_month[m][p_name] += 1
                    if w:
                        partners_by_week[w][p_name] += 1
                    continue

                ob_between = [ob for ob in cust_outbounds if prev["dt"] < ob["dt"] < curr["dt"]]
                outbound_attempted = len(ob_between) > 0
                has_recent_missed_outbound = any(
                    ob["is_answered"] == 0 and 0 < (curr["dt"] - ob["dt"]).total_seconds() <= 72 * 3600
                    for ob in ob_between
                )

                cat, ex_reason, is_cb_promise = _classify_pair(
                    prev, curr, diff_hours=diff_hours, has_recent_missed_outbound=has_recent_missed_outbound
                )

                # 30분 이내 부재 연타 병합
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
                    b["perceived_recontact"] += 1
                    if cat == "real_claim":
                        b["real_claim"] += 1
                        b["real_recontact"] += 1
                        if is_cb_promise:
                            b["callback_promise"] += 1
                            if not outbound_attempted:
                                b["callback_no_ob"] += 1
                    elif cat == "real_simple":
                        b["real_simple"] += 1
                        b["real_recontact"] += 1
                        if is_cb_promise:
                            b["callback_promise"] += 1
                            if not outbound_attempted:
                                b["callback_no_ob"] += 1
                    elif cat == "missed_or_drop":
                        b["missed_or_drop"] += 1
                    elif cat == "bot_ivr_handoff":
                        b["bot_ivr_handoff"] += 1
                    elif cat == "excluded_normal":
                        b["excluded_normal"] += 1

                if cat == "excluded_normal" and ex_reason:
                    exclude_reasons[ex_reason] += 1

                if cat in ("real_claim", "real_simple"):
                    transitions_real[f"{prev['channel']} → {curr['channel']}"] += 1
                    tag_label = (curr["tags"] if cat == "real_claim" and _is_claim_event(curr) else prev["tags"]) or curr["tags"] or "미분류"
                    top_tags_real[tag_label] += 1

                cases_list.append({
                    "dt": curr["dt_str"],
                    "year": y,
                    "month": m,
                    "week": w,
                    "hours": round(diff_hours, 1),
                    "category": cat,
                    "exclude_reason": ex_reason,
                    "is_callback_promise": is_cb_promise,
                    "outbound_attempted": outbound_attempted,
                    "customer": _mask_name(curr["name"] or prev["name"]),
                    "customer_full": (curr["name"] or prev["name"] or "-"),
                    "prev_id": prev["id"],
                    "curr_id": curr["id"],
                    "prev_agent": prev["agent"],
                    "curr_agent": curr["agent"],
                    "prev_channel": prev["channel"],
                    "curr_channel": curr["channel"],
                    "cross_channel": prev["channel"] != curr["channel"],
                    "prev_dt": prev["dt_str"],
                    "prev_tags": prev["tags"][:80],
                    "curr_tags": curr["tags"][:80],
                    "prev_action": (prev["action"] or prev["desc"])[:260],
                    "curr_issue": (curr["issue"] or curr["desc"])[:260],
                })

        def finalize_bucket(b):
            denom = b["customer_identifiable"] if b["customer_identifiable"] > 0 else b["customer_total"]
            b["coverage_pct"] = round(b["customer_identifiable"] / b["customer_total"] * 100, 1) if b["customer_total"] > 0 else 0.0
            b["perceived_rate"] = round(b["perceived_recontact"] / denom * 100, 2) if denom > 0 else 0.0
            b["real_rate"] = round(b["real_recontact"] / denom * 100, 2) if denom > 0 else 0.0
            b["real_claim_rate"] = round(b["real_claim"] / denom * 100, 2) if denom > 0 else 0.0
            b["real_simple_rate"] = round(b["real_simple"] / denom * 100, 2) if denom > 0 else 0.0
            b["missed_rate"] = round(b["missed_or_drop"] / denom * 100, 2) if denom > 0 else 0.0
            b["bot_ivr_rate"] = round(b["bot_ivr_handoff"] / denom * 100, 2) if denom > 0 else 0.0
            b["excluded_rate"] = round(b["excluded_normal"] / denom * 100, 2) if denom > 0 else 0.0
            b["partner_recontact_rate"] = round(b["partner_recontact"] / b["partner_total"] * 100, 2) if b["partner_total"] > 0 else 0.0
            return b

        finalize_bucket(overall)
        by_year_sorted = {k: finalize_bucket(by_year[k]) for k in sorted(by_year.keys())}
        by_month_sorted = {k: finalize_bucket(by_month[k]) for k in sorted(by_month.keys())}
        by_week_sorted = {k: finalize_bucket(by_week[k]) for k in sorted(by_week.keys())}
        by_channel_out = {k: finalize_bucket(by_channel[k]) for k in ["전화", "채팅", "네이버톡톡"] if k in by_channel}
        by_year_channel_out = {
            y: {ch: finalize_bucket(by_year_channel[y][ch]) for ch in ["전화", "채팅", "네이버톡톡"] if ch in by_year_channel[y]}
            for y in sorted(by_year_channel.keys())
        }
        by_month_channel_out = {
            m: {ch: finalize_bucket(by_month_channel[m][ch]) for ch in ["전화", "채팅", "네이버톡톡"] if ch in by_month_channel[m]}
            for m in sorted(by_month_channel.keys())
        }
        by_week_channel_out = {
            w: {ch: finalize_bucket(by_week_channel[w][ch]) for ch in ["전화", "채팅", "네이버톡톡"] if ch in by_week_channel[w]}
            for w in sorted(by_week_channel.keys())
        }
        partners_by_year_out = {
            y: [{"name": k, "count": v} for k, v in partners_by_year[y].most_common(12)]
            for y in sorted(partners_by_year.keys())
        }
        partners_by_month_out = {
            m: [{"name": k, "count": v} for k, v in partners_by_month[m].most_common(12)]
            for m in sorted(partners_by_month.keys())
        }
        partners_by_week_out = {
            w: [{"name": k, "count": v} for k, v in partners_by_week[w].most_common(12)]
            for w in sorted(partners_by_week.keys())
        }

        # 실질 재인입(클레임+단순) + AI이관 전부 포함 + 부재/제외 최근 400건
        cases_list.sort(key=lambda x: x["dt"], reverse=True)
        priority_cases = [c for c in cases_list if c["category"] in ("real_claim", "real_simple", "bot_ivr_handoff")]
        other_cases = [c for c in cases_list if c["category"] not in ("real_claim", "real_simple", "bot_ivr_handoff")][:400]
        merged_cases = sorted(priority_cases + other_cases, key=lambda x: x["dt"], reverse=True)

        return {
            "window_days": days,
            "summary": overall,
            "by_year": by_year_sorted,
            "by_month": by_month_sorted,
            "by_week": by_week_sorted,
            "by_channel": by_channel_out,
            "by_year_channel": by_year_channel_out,
            "by_month_channel": by_month_channel_out,
            "by_week_channel": by_week_channel_out,
            "transitions_real": [{"pair": k, "count": v} for k, v in transitions_real.most_common(10)],
            "top_tags_real": [{"tag": k, "count": v} for k, v in top_tags_real.most_common(12)],
            "top_partners": [{"name": k, "count": v} for k, v in partner_names.most_common(12)],
            "partners_by_year": partners_by_year_out,
            "partners_by_month": partners_by_month_out,
            "partners_by_week": partners_by_week_out,
            "exclude_reasons": [{"reason": k, "count": v} for k, v in exclude_reasons.most_common(10)],
            "cases": merged_cases,
        }

    return {
        "version": "v5_2tier",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "min_date": min_date,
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
        print(f"\n==================== [{wk} 기준 | 최종 v5 2단 구조 (2026년)] ====================")
        print(f"일반 고객 모수: {s['customer_total']:,}건 (식별 {s['coverage_pct']}%) | 제휴사(별도): {s['partner_total']:,}건 중 재인입 {s['partner_recontact']:,}건 ({s['partner_recontact_rate']}%)")
        print(f"★ [North Star] 고객 체감 전체 재인입: {s['perceived_recontact']:,}건 ({s['perceived_rate']}%) [30분 연타 {s['missed_burst_deduped']:,}건 병합]")
        print(f"   ├─ 1. 🎯 응대 후 실질 재인입: {s['real_recontact']:,}건 ({s['real_rate']}%) [콜백약속: {s['callback_promise']}건 / 미발신: {s['callback_no_ob']}건]")
        print(f"   │     ├─ 🔴 클레임 재인입:    {s['real_claim']:,}건 ({s['real_claim_rate']}%)")
        print(f"   │     └─ 🔵 단순 문의 재인입: {s['real_simple']:,}건 ({s['real_simple_rate']}%)")
        print(f"   ├─ 2. 📞 부재·시간외 재인입:  {s['missed_or_drop']:,}건 ({s['missed_rate']}%)")
        print(f"   ├─ 3. 🤖 AI(ALF)·IVR 이관:   {s['bot_ivr_handoff']:,}건 ({s['bot_ivr_rate']}%)")
        print(f"   └─ 4. 🚫 정상 진행 제외:      {s['excluded_normal']:,}건 ({s['excluded_rate']}%) ->", [(x["reason"], x["count"]) for x in w["exclude_reasons"]])
