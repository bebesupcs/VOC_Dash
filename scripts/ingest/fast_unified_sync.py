# -*- coding: utf-8 -*-
"""
fast_unified_sync.py
베베숲 CX팀 초고속 증분 VOC 데이터 통합 동기화 엔진

3대 데이터(채널톡 엑셀/API, 배송, 게시판)를 0.1초 단위로 파일 수정일(mtime)을 스마트 감지하여,
수정된 데이터만 초고속으로 증분 적재하고 대시보드(data.js, data.json)를 자동 갱신합니다.

- 변경사항 없을 시: 1초 미만 완료 (전체 FILE SKIP)
- 신규 데이터 수정 시: 약 15~20초 내 DB 적재 및 대시보드 패치 완료
"""

import os
import sys
import time
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

_CORE_DIR = Path(__file__).resolve().parent.parent / "core"
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))

from voc_paths import (
    BASE_DIR,
    SCRIPTS_DIR,
    DASHBOARD_DIR,
    LOGS_DIR,
    X_BASE,
    DB_PATH,
    ensure_utf8_stdout,
)

ensure_utf8_stdout()
LOGS_DIR.mkdir(parents=True, exist_ok=True)

# 로컬 스크립트 경로만 단일 소스로 사용
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def log(msg, log_file=None):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{now_str}] {msg}"
    print(line)
    if log_file:
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def is_excel_locked(path: Path) -> bool:
    """엑셀 편집 중 잠금 파일(~$파일명) 존재 여부 확인"""
    try:
        lock_file = path.parent / f"~${path.name}"
        return lock_file.exists()
    except Exception:
        return False


@contextmanager
def temp_excel_copy(src_path: Path):
    """원본 엑셀을 직접 열지 않고 임시 폴더로 복사본을 떠서 읽은 뒤 즉시 삭제 (파일 잠금 충돌 원천 방지)"""
    tmp_dir = Path(tempfile.mkdtemp(prefix="voc_excel_"))
    tmp_file = tmp_dir / src_path.name
    try:
        shutil.copy2(src_path, tmp_file)
        yield tmp_file
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def sync_shipments_fast(log_func=print):
    """배송 클레임(풀필먼트 / CJ초저온) 엑셀 증분 동기화"""
    t0 = time.time()
    log_func("▶ [1/4] 배송 클레임 엑셀 증분 점검...")

    if not DB_PATH.exists():
        log_func(f"  ❌ DB 파일을 찾을 수 없습니다: {DB_PATH}")
        return False, 0, 0

    try:
        import import_shipments as imp_ship
    except ImportError as e:
        log_func(f"  ❌ import_shipments 모듈 로드 실패: {e}")
        return False, 0, 0

    # 모든 연도(25년, 26년, 27년 등)의 배송 데이터 원본 폴더 동적 탐색 (네트워크 rglob 병목 없이 즉시 탐색)
    target_folders = sorted(
        [p for p in X_BASE.glob("*년/raw/배송 데이터 원본") if p.is_dir()],
        reverse=True
    )
    if not target_folders:
        target_folders = [
            X_BASE / "26년" / "raw" / "배송 데이터 원본",
            X_BASE / "25년" / "raw" / "배송 데이터 원본"
        ]

    files = []
    for folder in target_folders:
        if folder.exists():
            for f in folder.iterdir():
                if f.is_file() and not f.name.startswith("~$") and f.suffix.lower() in [".xlsx", ".xlsm", ".xlsb", ".xls"]:
                    if f.stat().st_size > 1024:
                        files.append(f)
                    else:
                        log_func(f"  ⚠️ 빈 파일 건너뜀 (0바이트): {f.name}")

    if not files:
        log_func("  - 검사 대상 배송 엑셀 파일이 없습니다.")
        return False, 0, 0

    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    cur = conn.cursor()
    tbl_exists = cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shipment_claims'").fetchone()
    if not tbl_exists:
        imp_ship.create_tables(conn)
        imp_ship.ensure_columns(conn)

    # 1회의 쿼리로 이미 처리된 파일 목록을 메모리로 고속 로드 (네트워크 왕복 병목 제거)
    cur.execute("SELECT source_file, file_modified_time FROM shipment_import_log WHERE status='OK'")
    processed_set = set(cur.fetchall())

    changed_files = 0
    total_inserted = 0
    total_updated = 0

    for path in files:
        if is_excel_locked(path):
            log_func(f"  ⏳ 엑셀 편집 중 감지(잠금 파일 존재) → 충돌 방지를 위해 이번 주기 건너뜀: {path.name}")
            continue
        m_time = imp_ship.mtime(path)
        if (path.name, m_time) in processed_set:
            continue  # 이미 처리된 파일은 메모리에서 0.0001초 만에 SKIP

        log_func(f"  ▶ 신규/수정 파일 감지: {path.name} (임시 복사본으로 안전 읽기)")
        with temp_excel_copy(path) as tmp_path:
            i, u, s = imp_ship.process_file(conn, tmp_path)
        conn.commit()
        changed_files += 1
        total_inserted += i
        total_updated += u
        log_func(f"    ✓ {path.name}: 신규 {i}건, 갱신 {u}건, 건너뜀 {s}건")

    conn.close()
    elapsed = time.time() - t0

    if changed_files > 0:
        log_func(f"  ✨ 배송 {changed_files}개 파일 변경 반영 완료 (신규 {total_inserted}건, {elapsed:.1f}초)")
        return True, total_inserted, total_updated
    else:
        log_func(f"  ✓ 배송 데이터 최신 상태 유지 중 (변경 없음, {elapsed:.2f}초)")
        return False, 0, 0


def sync_board_fast(log_func=print):
    """게시판 엑셀 일괄 고속 증분 동기화"""
    t0 = time.time()
    log_func("▶ [2/4] 게시판 수기접수 엑셀 증분 점검...")

    # 구글 스프레드시트 최신 게시판 데이터 자동 동기화
    try:
        from sync_gdrive_board import sync_board_from_google_sheet
        sync_board_from_google_sheet(log_func)
    except Exception as ge:
        log_func(f"  ⚠️ 구글 시트 게시판 자동 다운로드 건너뜀: {ge}")

    # 모든 연도(26년, 27년 등)의 게시판 엑셀 원본 파일 동적 탐색
    board_files = sorted(
        [p for p in X_BASE.glob("*년/raw/게시판 데이터 원본/게시판_*.xlsx") if p.is_file() and not p.name.startswith("~$") and p.stat().st_size > 1024],
        reverse=True
    )
    if not board_files:
        single_file = X_BASE / "26년" / "raw" / "게시판 데이터 원본" / "게시판_통합운영.xlsx"
        if single_file.exists() and single_file.stat().st_size > 1024:
            board_files = [single_file]

    if not board_files:
        log_func(f"  - 게시판 원본 파일 없음: {X_BASE / '26년' / 'raw' / '게시판 데이터 원본'}")
        return False, 0

    try:
        from import_boards import (
            read_board, date_parts, day_name_from_date,
            mall_columns, norm_date, clean, clean_num, mtime, now, rhash
        )

        conn = sqlite3.connect(str(DB_PATH), timeout=30)
        total_synced_rows = 0
        any_file_changed = False

        for board_file in board_files:
            if is_excel_locked(board_file):
                log_func(f"  ⏳ 엑셀 편집 중 감지(잠금 파일 존재) → 이번 주기 건너뜀: {board_file.name}")
                continue
            mod_time = mtime(board_file)

            # 이미 처리된 파일인지 mtime 확인
            row = conn.execute("""
                SELECT COUNT(*) FROM board_import_log
                WHERE source_path = ? AND file_modified_time = ? AND status = 'OK'
            """, (str(board_file), mod_time)).fetchone()

            if row and row[0] > 0:
                continue

            log_func(f"  ▶ 게시판 파일 수정 감지: {board_file.name} (임시 복사본으로 안전 파싱 중...)")
            with temp_excel_copy(board_file) as tmp_board:
                df, sheet = read_board(tmp_board)
            if df is None:
                log_func(f"  ❌ 게시판 시트를 읽을 수 없습니다: {board_file.name}")
                continue

            date_col = "일자"
            df = df[df["일자"].notna()].copy()
            df["__date"] = df[date_col].apply(norm_date)
            df = df[df["__date"] != ""].copy()
            # '전체합계' 중복합산 방지 (개별 몰 컬럼만 수집)
            malls = [c for c in mall_columns(df) if "합계" not in str(c) and "total" not in str(c).lower()]

            batch_rows = []
            now_time = now()
            source_file = board_file.name
            source_path = str(board_file)

            for _, r in df.iterrows():
                d = r["__date"]
                parts = date_parts(d)
                day_name = day_name_from_date(d)

                for mall_col in malls:
                    mall = clean(mall_col)
                    count = clean_num(r.get(mall_col, 0))
                    bkey = f"{d}_{mall}"

                    base_dict = {
                        "board_key": bkey,
                        "date": d,
                        "year": parts["year"],
                        "month": parts["month"],
                        "week_num": parts["week_num"],
                        "week": parts["week"],
                        "week_of_month": parts["week_of_month"],
                        "week_start_date": parts["week_start_date"],
                        "week_end_date": parts["week_end_date"],
                        "quarter": parts["quarter"],
                        "day_name": day_name,
                        "mall_name": mall,
                        "board_count": count,
                    }
                    row_hash = rhash(base_dict)

                    batch_rows.append((
                        bkey, d, str(parts["year"] or ""), parts["month"] or "",
                        parts["week_num"], parts["week"] or "", parts["week_of_month"] or "",
                        parts["week_start_date"] or "", parts["week_end_date"] or "",
                        parts["quarter"] or "", day_name or "", mall, count,
                        source_file, source_path, sheet, mod_time, now_time, row_hash
                    ))

            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")

            cur.executemany("""
                INSERT OR REPLACE INTO board_daily_counts (
                    board_key, date, year, month, week_num, week, week_of_month,
                    week_start_date, week_end_date, quarter, day_name, mall_name,
                    board_count, __source_file, __source_path, __source_sheet,
                    __file_modified_time, __imported_at, __row_hash
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?
                )
            """, batch_rows)

            cur.execute("""
                INSERT INTO board_import_log (
                    source_file, source_path, source_sheet, inserted_count,
                    updated_count, skipped_count, file_modified_time, imported_at,
                    status, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                source_file, source_path, sheet, len(batch_rows), 0, 0,
                mod_time, now_time, "OK", f"fast_batch_upsert: rows={len(batch_rows)}"
            ))

            conn.commit()
            any_file_changed = True
            total_synced_rows += len(batch_rows)

        conn.close()
        elapsed = time.time() - t0
        if any_file_changed:
            log_func(f"  ✨ 게시판 {total_synced_rows:,}건 고속 동기화 완료! ({elapsed:.1f}초)")
            return True, total_synced_rows
        else:
            log_func(f"  ✓ 게시판 데이터 최신 상태 유지 중 (변경 없음, {elapsed:.2f}초)")
            return False, 0

    except Exception as e:
        log_func(f"  ❌ 게시판 동기화 오류: {e}")
        return False, 0


def sync_channeltalk_excel_fast(log_func=print):
    """채널톡 다운로드 원본 엑셀 증분 동기화 (raw/채널톡 데이터 원본)"""
    t0 = time.time()
    log_func("▶ [3/4] 채널톡 다운로드 엑셀 증분 점검...")

    if not DB_PATH.exists():
        log_func(f"  ❌ DB 파일을 찾을 수 없습니다: {DB_PATH}")
        return False, 0, 0

    try:
        from import_channeltalk_db import (
            find_excel_files, is_file_processed, read_sheet,
            USERCHAT_SHEETS, MEET_SHEETS, OLD_MEET_SHEETS, MANAGER_SHEETS,
            process_userchat, process_meet, process_manager,
            refresh_standard_meet_reason_flags, clean_id
        )
        import pandas as pd

        files = find_excel_files(X_BASE)
        if not files:
            log_func("  - 채널톡 엑셀 파일이 없습니다.")
            return False, 0, 0

        conn = sqlite3.connect(str(DB_PATH), timeout=30)
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")

        changed_files = 0
        total_inserted = 0
        total_updated = 0

        for path in files:
            if is_excel_locked(path):
                log_func(f"  ⏳ 엑셀 편집 중 감지(잠금 파일 존재) → 이번 주기 건너뜀: {path.name}")
                continue
            if is_file_processed(conn, path):
                continue  # 이미 처리된 파일은 0.001초만에 SKIP

            log_func(f"  ▶ 채널톡 신규/수정 파일 감지: {path.name} (임시 복사본으로 안전 읽기)")
            processed_any = False

            with temp_excel_copy(path) as tmp_path:
                # 1. UserChat
                df, sheet = read_sheet(tmp_path, USERCHAT_SHEETS)
                if df is not None:
                    i, u, s = process_userchat(conn, df, path, sheet)
                    total_inserted += i
                    total_updated += u
                    processed_any = True
                    log_func(f"    ✓ {sheet} → userchat: 신규 {i}건, 갱신 {u}건, 건너뜀 {s}건")

                # 2. Meet data
                df_new, sheet_new = read_sheet(tmp_path, MEET_SHEETS)
                df_old, sheet_old = read_sheet(tmp_path, OLD_MEET_SHEETS)
                meet_dfs = []
                if df_new is not None and not df_new.dropna(how="all").empty:
                    meet_dfs.append((df_new, sheet_new))
                if df_old is not None and not df_old.dropna(how="all").empty:
                    meet_dfs.append((df_old, sheet_old))

                if meet_dfs:
                    combined = []
                    for df_meet, sheet_meet in meet_dfs:
                        temp = df_meet.copy()
                        temp["__origin_sheet"] = sheet_meet
                        combined.append(temp)
                    df_meet_all = pd.concat(combined, ignore_index=True, sort=False)

                    def get_meet_dedupe_key(row):
                        meet_id = clean_id(row.get("meetId", ""))
                        old_id = clean_id(row.get("id", ""))
                        return meet_id or old_id

                    df_meet_all["__meet_dedupe_key"] = df_meet_all.apply(get_meet_dedupe_key, axis=1)
                    df_meet_all = df_meet_all[df_meet_all["__meet_dedupe_key"].astype(str).str.strip() != ""].copy()
                    df_meet_all = df_meet_all.drop_duplicates(subset=["__meet_dedupe_key"], keep="first")

                    meet_i = meet_u = meet_s = 0
                    for origin_sheet in [sheet_new, sheet_old]:
                        if not origin_sheet:
                            continue
                        part = df_meet_all[df_meet_all["__origin_sheet"] == origin_sheet].copy()
                        if part.empty:
                            continue
                        part = part.drop(columns=["__meet_dedupe_key", "__origin_sheet"], errors="ignore")
                        part = part.dropna(axis=1, how="all")
                        i, u, s = process_meet(conn, part, path, origin_sheet)
                        meet_i += i
                        meet_u += u
                        meet_s += s

                    total_inserted += meet_i
                    total_updated += meet_u
                    processed_any = True
                    log_func(f"    ✓ meet data 통합 → standard_meet: 신규 {meet_i}건, 갱신 {meet_u}건")

                # 3. Manager
                df_mgr, sheet_mgr = read_sheet(tmp_path, MANAGER_SHEETS)
                if df_mgr is not None:
                    i, u, s = process_manager(conn, df_mgr, path, sheet_mgr)
                    total_inserted += i
                    total_updated += u
                    processed_any = True

            if processed_any:
                conn.commit()
                changed_files += 1

        if changed_files > 0:
            refresh_standard_meet_reason_flags(conn)
            conn.commit()

        conn.close()
        elapsed = time.time() - t0

        if changed_files > 0:
            log_func(f"  ✨ 채널톡 {changed_files}개 엑셀 파일 적재 완료 (신규 {total_inserted}건, {elapsed:.1f}초)")
            return True, total_inserted, total_updated
        else:
            log_func(f"  ✓ 채널톡 엑셀 최신 상태 유지 중 (변경 없음, {elapsed:.2f}초)")
            return False, 0, 0

    except Exception as e:
        log_func(f"  ❌ 채널톡 엑셀 증분 동기화 오류: {e}")
        return False, 0, 0


def sync_channeltalk_api_fast(days=7, log_func=print):
    """채널톡 Open API 증분 동기화 (기본 최근 7일치)"""
    t0 = time.time()
    log_func(f"▶ 채널톡 API 증분 동기화 점검 (최근 {days}일)...")

    try:
        import importlib
        import sync_channeltalk_api
        importlib.reload(sync_channeltalk_api)
        # export_dashboard=False (모든 수집 완료 후 마지막에 1회만 고속 추출)
        summary = sync_channeltalk_api.run_sync(days=days, export_dashboard=False)
        elapsed = time.time() - t0
        log_func(f"  ✓ 채널톡 API 상담 동기화 완료 ({elapsed:.1f}초)")
        return True, summary
    except Exception as e:
        log_func(f"  ℹ 채널톡 API 동기화 건너뜀 또는 미설정: {e}")
        return False, str(e)


def sync_board_auto_from_channeltalk(log_func=print):
    """채널톡 연동 외부몰(mediumName) 기반 게시판 하이브리드 자동 카운팅 (config/voc_settings.json 기준)"""
    t0 = time.time()
    try:
        from core.voc_settings import get_board_auto_config
        from import_boards import date_parts, day_name_from_date, now, rhash
        ba = get_board_auto_config()
    except Exception as e:
        log_func(f"  ⚠️ 게시판 자동 카운팅 설정 로드 건너뜀: {e}")
        return False, 0

    if not ba.get("enabled") or not ba.get("medium_name_to_mall_lower"):
        return False, 0

    start_date = ba["start_date"]
    med_map = ba["medium_name_to_mall_lower"]
    auto_malls = sorted(set(med_map.values()))

    if not DB_PATH.exists():
        return False, 0

    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    cur = conn.cursor()

    # 1. start_date 이후 userchat에서 연동 몰별·일자별 자동 집계
    rows = cur.execute("""
        SELECT COALESCE(report_date, DATE(managedAt)) AS dt, LOWER(TRIM(COALESCE(mediumName, ''))) AS med, COUNT(*) AS cnt
        FROM userchat
        WHERE COALESCE(report_date, DATE(managedAt)) >= ?
          AND TRIM(COALESCE(mediumName, '')) != ''
        GROUP BY dt, med
    """, (start_date,)).fetchall()

    # (dt, mall_name) -> count 합산
    auto_counts = {}
    dates_seen = set()
    for dt, med, cnt in rows:
        if not dt:
            continue
        mall = med_map.get(med)
        if mall:
            dates_seen.add(dt)
            auto_counts[(dt, mall)] = auto_counts.get((dt, mall), 0) + int(cnt or 0)

    # start_date 이후 기존 board_daily_counts에 있는 날짜도 포함해 연동 몰 수기값과의 이중 합산 원천 차단
    existing_dates = cur.execute(
        "SELECT DISTINCT date FROM board_daily_counts WHERE date >= ?", (start_date,)
    ).fetchall()
    for (dt,) in existing_dates:
        if dt:
            dates_seen.add(dt)

    if not dates_seen:
        conn.close()
        return False, 0

    now_time = now()
    batch_rows = []
    total_auto_cnt = 0
    for d in sorted(dates_seen):
        parts = date_parts(d)
        day_name = day_name_from_date(d)
        for mall in auto_malls:
            cnt = auto_counts.get((d, mall), 0)
            total_auto_cnt += cnt
            bkey = f"{d}_{mall}"
            base_dict = {
                "board_key": bkey, "date": d,
                "year": parts["year"], "month": parts["month"],
                "week_num": parts["week_num"], "week": parts["week"],
                "week_of_month": parts["week_of_month"],
                "week_start_date": parts["week_start_date"],
                "week_end_date": parts["week_end_date"],
                "quarter": parts["quarter"], "day_name": day_name,
                "mall_name": mall, "board_count": cnt,
            }
            batch_rows.append((
                bkey, d, str(parts["year"] or ""), parts["month"] or "",
                parts["week_num"], parts["week"] or "", parts["week_of_month"] or "",
                parts["week_start_date"] or "", parts["week_end_date"] or "",
                parts["quarter"] or "", day_name or "", mall, cnt,
                "ChannelTalk_AutoBoard", "ChannelTalk_mediumName", "AutoBoard",
                now_time, now_time, rhash(base_dict)
            ))

    cur.executemany("""
        INSERT OR REPLACE INTO board_daily_counts (
            board_key, date, year, month, week_num, week, week_of_month,
            week_start_date, week_end_date, quarter, day_name, mall_name,
            board_count, __source_file, __source_path, __source_sheet,
            __file_modified_time, __imported_at, __row_hash
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?
        )
    """, batch_rows)
    conn.commit()
    conn.close()

    elapsed = time.time() - t0
    log_func(f"  ✨ [게시판 자동 카운팅] {start_date}~ 연동 {len(auto_malls)}개 몰 총 {total_auto_cnt}건 자동 병합 완료 ({elapsed:.2f}초)")
    return True, total_auto_cnt


def run_fast_patch(force_export=False, sync_api=False, api_days=7):
    """통합 원터치 고속 패치 실행 함수"""
    t_start = time.time()
    today_str = datetime.now().strftime("%Y%m%d")
    log_file = LOGS_DIR / f"fast_sync_{today_str}.log"

    log("=" * 60, log_file)
    log("🚀 [패치 시작] 채널톡(엑셀/API) · 배송 · 게시판 · 구글시트 초고속 통합 동기화", log_file)
    log("=" * 60, log_file)

    # 1. 구글 스프레드시트 태그 마스터 동기화
    tag_changed = False
    try:
        import importlib
        import sync_tag_master
        importlib.reload(sync_tag_master)
        tag_changed, _ = sync_tag_master.sync_tag_master_to_db(lambda m: log(m, log_file))
    except Exception as e:
        log(f"  ⚠️ 구글 시트 태그 마스터 동기화 건너뜀: {e}", log_file)

    # 2. 배송 클레임 엑셀 동기화
    shipment_changed, ship_ins, ship_upd = sync_shipments_fast(lambda m: log(m, log_file))

    # 3. 게시판 수기접수 엑셀 동기화
    board_changed, board_rows = sync_board_fast(lambda m: log(m, log_file))

    # 4. 채널톡 원본 엑셀 증분 동기화 (raw/채널톡 데이터 원본)
    ct_excel_changed, ct_ins, ct_upd = sync_channeltalk_excel_fast(lambda m: log(m, log_file))

    # 5. 채널톡 API 증분 동기화 (옵션)
    ct_api_changed = False
    if sync_api:
        ct_api_changed, _ = sync_channeltalk_api_fast(days=api_days, log_func=lambda m: log(m, log_file))

    # 5-2. 채널톡 연동 외부몰 게시판 하이브리드 자동 카운팅 병합 (config/voc_settings.json 기준)
    auto_board_changed, _ = sync_board_auto_from_channeltalk(lambda m: log(m, log_file))

    any_changed = tag_changed or shipment_changed or board_changed or ct_excel_changed or ct_api_changed or auto_board_changed or force_export

    if any_changed:
        log("▶ [대시보드 반영] VOC 웹 대시보드 실데이터(data.js, data.json) 고속 추출 중...", log_file)
        t_exp = time.time()
        try:
            import importlib
            import export_dashboard_data
            importlib.reload(export_dashboard_data)
            resolved_db = export_dashboard_data.resolve_db_path(str(DB_PATH))
            export_dashboard_data.extract_dashboard_data(resolved_db, DASHBOARD_DIR)
            log(f"  ✨ 대시보드 데이터 갱신 완료! ({time.time() - t_exp:.1f}초)", log_file)
        except Exception as e:
            log(f"  ❌ 대시보드 데이터 추출 오류: {e}", log_file)
    else:
        log("  ✓ 모든 데이터가 이미 최신 상태입니다. (대시보드 재추출 불필요)", log_file)

    # 6. NAS -> D:\VOC_SHARE 로컬 단일 백업 자동 미러링
    try:
        from backup_sync_nas_to_local import run_full_backup_sync
        log("▶ [로컬 백업 동기화] D:\\VOC_SHARE 미러링 진행 중...", log_file)
        run_full_backup_sync()
    except Exception as be:
        log(f"  ⚠️ 로컬 백업 자동 동기화 건너뜀: {be}", log_file)

    # 7. 개발 소스 코드 NAS 및 Git 자동 백업 (X:\_개발소스_백업)
    try:
        from backup_source_code import backup_source_to_nas
        backup_source_to_nas(log_func=lambda m: log(m, log_file))
    except Exception as se:
        log(f"  ⚠️ 개발 소스 코드 백업 건너뜀: {se}", log_file)

    total_time = time.time() - t_start
    log("=" * 60, log_file)
    log(f"🎉 [패치 완료] 총 소요 시간: {total_time:.1f}초 (변경반영: {any_changed})", log_file)
    log("=" * 60, log_file)

    return {
        "success": True,
        "changed": any_changed,
        "duration": round(total_time, 1),
        "details": {
            "shipment_changed": shipment_changed,
            "shipment_inserted": ship_ins,
            "board_changed": board_changed,
            "board_rows": board_rows,
            "channeltalk_excel_changed": ct_excel_changed,
            "channeltalk_excel_inserted": ct_ins,
            "channeltalk_api_synced": ct_api_changed
        }
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Fast Unified VOC Sync & Patch")
    parser.add_argument("--force", action="store_true", help="Force re-export dashboard data")
    parser.add_argument("--sync-api", action="store_true", help="Run ChannelTalk API sync")
    parser.add_argument("--days", type=int, default=7, help="ChannelTalk sync days back")
    args = parser.parse_args()

    run_fast_patch(force_export=args.force, sync_api=args.sync_api, api_days=args.days)
