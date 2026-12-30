# -*- coding: utf-8 -*-
"""
db_views.py
SQLite 메인 뷰(fact_voc) 및 성능 인덱스 단일 관리 모듈 (Single Source of Truth)

- Power BI 미사용에 따라 레거시 vw_standard_meet 뷰는 제거합니다.
- fact_voc 뷰는 대시보드/리포트/분석 모듈에서 실제 사용하는 컬럼만 유지합니다.
"""

DB_INDEXES = [
    ("idx_userchat_report_date", "userchat", "report_date"),
    ("idx_userchat_managed_at", "userchat", "managedAt"),
    ("idx_userchat_assignee_id", "userchat", "assigneeId"),
    ("idx_userchat_journey", "userchat", "journey"),
    ("idx_board_date", "board_daily_counts", "date"),
    ("idx_board_week_start", "board_daily_counts", "week_start_date"),
    ("idx_board_import_lookup", "board_import_log", "source_path, file_modified_time, status"),
    ("idx_shipment_week_start", "shipment_claims", "week_start_date"),
    ("idx_shipment_claim_date", "shipment_claims", "claim_date"),
    ("idx_shipment_import_lookup", "shipment_import_log", "source_file, file_modified_time, status"),
    ("idx_standard_meet_chat_id", "standard_meet", "user_chat_id"),
    ("idx_standard_meet_started_at", "standard_meet", "started_at"),
    ("idx_tag_master_full_tag", "tag_master", "full_tag"),
]


def drop_legacy_powerbi_views(conn):
    """더 이상 사용하지 않는 Power BI 전용 뷰를 제거합니다."""
    conn.execute("DROP VIEW IF EXISTS vw_standard_meet")


def create_fact_voc_view(conn):
    """베베숲 VOC 대시보드/리포트 공용 fact_voc 뷰를 생성/갱신합니다.

    config/voc_settings.json의 operational_week 설정(기본: 수요일~차주 화요일)을 동적으로 반영합니다.
    """
    try:
        from core.voc_settings import get_sqlite_week_start_offset, get_sqlite_anchor_offset
        ws_offset = get_sqlite_week_start_offset()
        anchor_offset = get_sqlite_anchor_offset()
    except Exception:
        ws_offset = 4
        anchor_offset = 2

    drop_legacy_powerbi_views(conn)
    conn.execute("DROP VIEW IF EXISTS fact_voc")
    conn.execute(f"""
    CREATE VIEW fact_voc AS
    WITH base AS (
        SELECT
            uc.*,
            COALESCE(uc.report_date, DATE(uc.managedAt)) AS __basis_date
        FROM userchat uc
    ),
    period_week AS (
        SELECT
            base.*,
            DATE(
                __basis_date,
                '-' || ((CAST(STRFTIME('%w', __basis_date) AS INTEGER) + {ws_offset}) % 7) || ' days'
            ) AS __week_start_date
        FROM base
    ),
    periods AS (
        SELECT
            period_week.*,
            DATE(__week_start_date, '+6 days') AS __week_end_date,
            DATE(__week_start_date, '+{anchor_offset} days') AS __week_anchor_date
        FROM period_week
    )
    SELECT
        p.id,

        -- 기준일 및 운영 시간대
        p.__basis_date AS date,
        p.__basis_date AS report_date,
        p.business_date,
        p.is_after_hours,
        p.is_weekend,
        p.operation_status,

        -- 원본 및 대시보드 조회 표준 컬럼
        p.managedAt,
        p.managedAt AS managed_at,
        p.name,
        p.name AS customer_name,
        p.description,
        p.tags,
        p.tags AS full_tag,
        p.direction,
        p.assigneeId,
        p.assigneeId AS assignee_id,
        mgr.name AS manager_name,
        p.mediumName,
        p.mediumName AS medium_name,
        p.mediumType,
        p.mediumType AS medium_type,
        p.alfTriggered,
        p.alfTriggered AS alf_triggered,
        p.ai_status,
        p.closedAt,

        -- VOC 유형 및 채널 분류
        CASE
            WHEN TRIM(COALESCE(p.journey, '')) IN ('배송/수령', '사후관리/클레임', '제품사용')
                THEN '클레임'
            ELSE '단순'
        END AS voc_type,

        CASE
            WHEN LOWER(TRIM(COALESCE(p.mediumName, ''))) IN ('phonenumber', 'phone_number', 'phone')
              OR LOWER(TRIM(COALESCE(p.mediumType, ''))) IN ('phone', 'phonenumber', 'phone_number')
                THEN '콜'
            WHEN LOWER(TRIM(COALESCE(p.mediumName, ''))) IN ('', 'native', 'appnavertalk', 'appkakao')
                THEN '채팅'
            ELSE '게시판'
        END AS channel_type,

        -- 태그/여정
        p.journey,
        p.tag_a,
        p.tag_b,
        p.tag_c,

        -- AI/응대 지표
        p.profile_csat,
        p.is_ai_inflow,
        p.is_ai_completed,
        p.is_ai_transferred,
        p.is_non_phone_inbound,
        p.is_ai_handled,
        p.is_agent_handled,
        p.handle_type,

        -- 목~수 운영주차
        CAST(STRFTIME('%Y', p.__week_anchor_date) AS INTEGER) AS year,
        STRFTIME('%Y-%m', p.__week_anchor_date) AS month,
        CAST(STRFTIME('%V', p.__week_start_date) AS INTEGER) AS week_num,
        'W' || STRFTIME('%V', p.__week_start_date) AS week,
        PRINTF(
            '%d월 %d주',
            CAST(STRFTIME('%m', p.__week_anchor_date) AS INTEGER),
            CAST((CAST(STRFTIME('%d', p.__week_anchor_date) AS INTEGER) - 1) / 7 AS INTEGER) + 1
        ) AS week_of_month,
        p.__week_start_date AS week_start_date,
        p.__week_end_date AS week_end_date,
        'Q' || (
            CAST((CAST(STRFTIME('%m', p.__week_anchor_date) AS INTEGER) - 1) / 3 AS INTEGER) + 1
        ) AS quarter,
        p.__schema_year,

        -- description 파싱 결과
        ud.product_name,
        ud.manufacture_date,
        ud.mall_name,
        ud.order_no,
        ud.shipment_type,
        ud.invoice_no,
        ud.customer_issue,
        ud.cs_action,
        ud.special_note,
        ud.quality_send_yn
    FROM periods p
    LEFT JOIN userchat_description ud
        ON p.id = ud.id
    LEFT JOIN manager mgr
        ON CAST(p.assigneeId AS TEXT) = CAST(mgr.id AS TEXT)
    """)


def ensure_db_indexes(conn):
    """주요 조회 컬럼에 인덱스를 보장합니다."""
    existing_tables = {
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    for idx_name, tbl, cols in DB_INDEXES:
        if tbl in existing_tables:
            conn.execute(f'CREATE INDEX IF NOT EXISTS "{idx_name}" ON "{tbl}" ({cols})')
