# -*- coding: utf-8 -*-
"""
backfill_userchat_userid.py
채널톡 원본 엑셀 파일들(25년/26년 raw/채널톡 데이터 원본)에서
userId, reopened, reopenCount 컬럼을 초고속으로 추출하여
SQLite DB (userchat)에 백필(Backfill)합니다.
"""

import os
import sys
import time
import sqlite3
from pathlib import Path
import openpyxl

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

CANDIDATE_BASES = [
    Path("/data"),
    Path("/volume1/data/11. VOC, CCM 자료 등/1. VOC 불만접수현황"),
    Path("/volume1/DATA/11. VOC, CCM 자료 등/1. VOC 불만접수현황"),
    Path(r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황"),
]
X_BASE = next((p for p in CANDIDATE_BASES if p.exists()), CANDIDATE_BASES[-1])
DB_PATH = X_BASE / "db" / "channeltalk_voc.db"

USERCHAT_SHEET_CANDIDATES = {"userchat", "userchat data", "user_chat", "user_chat_data"}


def clean_str(val):
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in ("none", "nan", "nat"):
        return ""
    if s.endswith(".0") and s[:-2].isdigit():
        return s[:-2]
    return s


def parse_bool_int(val):
    if val is None:
        return 0
    if isinstance(val, bool):
        return 1 if val else 0
    s = str(val).strip().lower()
    return 1 if s in ("true", "1", "yes", "y") else 0


def parse_int(val):
    if val is None:
        return 0
    try:
        return int(float(val))
    except Exception:
        return 0


def backfill():
    t0 = time.time()
    print(f"[1/4] DB 연결: {DB_PATH}")
    conn = sqlite3.connect(str(DB_PATH), timeout=60)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA synchronous=NORMAL")

    # 1. 컬럼 확인 및 추가
    existing_cols = {r[1] for r in cur.execute("PRAGMA table_info(userchat)").fetchall()}
    for col_name, col_type in [("userId", "TEXT"), ("reopened", "INTEGER"), ("reopenCount", "INTEGER")]:
        if col_name not in existing_cols:
            print(f"  + 컬럼 추가: userchat.{col_name} ({col_type})")
            cur.execute(f"ALTER TABLE userchat ADD COLUMN {col_name} {col_type}")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_userchat_userid ON userchat(userId)")
    conn.commit()

    # 2. 원본 엑셀 파일 탐색
    raw_files = []
    for folder in sorted(X_BASE.glob("*년/raw/채널톡 데이터 원본")):
        if folder.is_dir():
            for f in sorted(folder.glob("*.xlsx")):
                if not f.name.startswith("~$") and f.stat().st_size > 1024:
                    raw_files.append(f)

    print(f"[2/4] 채널톡 원본 엑셀 파일 {len(raw_files)}개 발견")

    updates = {}  # id -> (userId, reopened, reopenCount)
    for idx, fpath in enumerate(raw_files, 1):
        try:
            wb = openpyxl.load_workbook(str(fpath), read_only=True, data_only=True)
            target_sheet = None
            for sname in wb.sheetnames:
                if sname.strip().lower() in USERCHAT_SHEET_CANDIDATES:
                    target_sheet = sname
                    break
            if not target_sheet:
                wb.close()
                continue

            ws = wb[target_sheet]
            rows_iter = ws.iter_rows(values_only=True)
            header = next(rows_iter, None)
            if not header:
                wb.close()
                continue

            h_map = {str(h).strip().lower(): i for i, h in enumerate(header) if h is not None}
            idx_id = h_map.get("id")
            if idx_id is None and h_map.get("managedat") == 1:
                idx_id = 0  # A1 셀 오타(예: 202611.xlsx 'rlaerla') 보정
            idx_uid = h_map.get("userid") if "userid" in h_map else h_map.get("user_id")
            idx_reopened = h_map.get("reopened")
            idx_reopen_cnt = h_map.get("reopencount") if "reopencount" in h_map else h_map.get("reopen_count")

            if idx_id is None or idx_uid is None:
                print(f"  [{idx}/{len(raw_files)}] {fpath.name}: id 또는 userId 컬럼 없음 (SKIP)")
                wb.close()
                continue

            cnt_file = 0
            for row in rows_iter:
                if idx_id >= len(row):
                    continue
                cid = clean_str(row[idx_id])
                if not cid:
                    continue
                uid = clean_str(row[idx_uid]) if idx_uid < len(row) else ""
                reop = parse_bool_int(row[idx_reopened]) if (idx_reopened is not None and idx_reopened < len(row)) else 0
                reop_cnt = parse_int(row[idx_reopen_cnt]) if (idx_reopen_cnt is not None and idx_reopen_cnt < len(row)) else 0
                if uid:
                    updates[cid] = (uid, reop, reop_cnt)
                    cnt_file += 1
            wb.close()
            print(f"  [{idx}/{len(raw_files)}] {fpath.name} ({target_sheet}): {cnt_file:,}건 추출")
        except Exception as e:
            print(f"  ⚠️ {fpath.name} 읽기 오류: {e}")

    print(f"[3/4] 총 {len(updates):,}건 고유 chat_id 매핑 완료 -> DB 일괄 업데이트 중...")
    batch = [(uid, reop, reop_cnt, cid) for cid, (uid, reop, reop_cnt) in updates.items()]
    cur.executemany(
        "UPDATE userchat SET userId = ?, reopened = ?, reopenCount = ? WHERE id = ?",
        batch
    )
    conn.commit()

    # 4. 결과 점검
    cur.execute("""
        SELECT 
            COUNT(*) as total,
            SUM(CASE WHEN userId IS NOT NULL AND TRIM(userId) != '' THEN 1 ELSE 0 END) as has_uid,
            SUM(CASE WHEN managedAt >= '2026-01-01' THEN 1 ELSE 0 END) as total_26,
            SUM(CASE WHEN managedAt >= '2026-01-01' AND userId IS NOT NULL AND TRIM(userId) != '' THEN 1 ELSE 0 END) as has_uid_26,
            SUM(CASE WHEN managedAt >= '2026-01-01' AND reopened = 1 THEN 1 ELSE 0 END) as reopened_26
        FROM userchat
    """)
    total, has_uid, total_26, has_uid_26, reopened_26 = cur.fetchone()
    conn.close()

    elapsed = time.time() - t0
    print(f"\n[4/4] 백필 완료! ({elapsed:.1f}초)")
    print(f"  - 전체 userchat: {has_uid:,} / {total:,} ({has_uid/total*100:.1f}%) userId 매핑됨")
    print(f"  - 2026년 userchat: {has_uid_26:,} / {total_26:,} ({has_uid_26/total_26*100:.1f}%) userId 매핑됨 (재오픈 건: {reopened_26:,}건)")


if __name__ == "__main__":
    backfill()
