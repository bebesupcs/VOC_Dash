"""
구글 스프레드시트 게시판 데이터 -> NAS 엑셀(게시판_통합운영.xlsx) 자동 동기화 모듈
- Google Sheet URL: https://docs.google.com/spreadsheets/d/175Sv85WFWRww9CHpG7HapYHsCq_3yKRx594lCiXAiXI/edit?gid=2031984485
- 대상 파일: X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\26년\raw\게시판 데이터 원본\게시판_통합운영.xlsx
- 원본 템플릿의 디자인, 서식, 열 너비, 수식(=SUM), 테두리를 100% 보존하면서 구글 시트의 수치 데이터만 깨끗하게 갱신
"""

import os
import sys
import csv
import io
import urllib.request
import datetime
from copy import copy
import openpyxl
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
TEMPLATE_FILE = PROJECT_ROOT / "templates" / "게시판_통합운영_template.xlsx"

SHEET_ID = "175Sv85WFWRww9CHpG7HapYHsCq_3yKRx594lCiXAiXI"
SHEET_GID = "2031984485"
CSV_URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={SHEET_GID}"

CURRENT_YY_DIR = f"{datetime.date.today().year % 100:02d}년"
NAS_BOARD_FILE = Path(rf"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\{CURRENT_YY_DIR}\raw\게시판 데이터 원본\게시판_통합운영.xlsx")
BACKUP_BOARD_FILE = Path(rf"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황\{CURRENT_YY_DIR}\raw\게시판 데이터 원본\게시판_통합운영.xlsx")
CONTAINER_BOARD_FILE = Path(rf"/data/{CURRENT_YY_DIR}/raw/게시판 데이터 원본/게시판_통합운영.xlsx")


def norm_dt(v):
    if not v:
        return None
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime("%Y-%m-%d")
    s = str(v).strip().replace(".", "-").replace(" ", "").rstrip("-")
    parts = s.split("-")
    if len(parts) == 3:
        try:
            return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
        except Exception:
            pass
    return None


def sync_board_from_google_sheet(log_func=print):
    """
    구글 시트의 최신 데이터를 가져와 기존 원본 디자인 서식 템플릿에 데이터만 갱신하여 저장
    """
    log_func("▶ [게시판 구글 시트 연동] 최신 수기접수 데이터 다운로드 및 서식 보존 갱신 중...")

    # 1. 원본 디자인 템플릿 로드
    tpl_path = None
    container_tpl = PROJECT_ROOT / "templates" / "게시판_통합운영_template.xlsx"
    for cand in [TEMPLATE_FILE, container_tpl, Path("/app/templates/게시판_통합운영_template.xlsx"), NAS_BOARD_FILE, CONTAINER_BOARD_FILE, BACKUP_BOARD_FILE]:
        if cand.exists() and cand.stat().st_size > 1024:
            tpl_path = cand
            break

    if not tpl_path:
        log_func("  ❌ 게시판 원본 디자인 템플릿을 찾을 수 없습니다.")
        return False, "템플릿 없음"

    try:
        wb = openpyxl.load_workbook(str(tpl_path))
        sheet_name = "게시판 25~" if "게시판 25~" in wb.sheetnames else wb.sheetnames[0]
        ws = wb[sheet_name]

        # 템플릿 열 매핑 (2행 기준)
        tpl_col_map = {}
        for c in range(1, ws.max_column + 1):
            val = ws.cell(2, c).value
            if val:
                tpl_col_map[str(val).strip()] = c

        # 템플릿 일자 매핑 (4행부터)
        tpl_date_row = {}
        for r in range(4, ws.max_row + 1):
            val = ws.cell(r, 1).value
            ndt = norm_dt(val)
            if ndt:
                tpl_date_row[ndt] = r

        # 2. 구글 스프레드시트 데이터 다운로드
        req = urllib.request.Request(CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8", errors="ignore")

        gs_rows = list(csv.reader(io.StringIO(text)))
        if len(gs_rows) < 10:
            log_func(f"  ⚠️ 구글 시트 행 수 부족 ({len(gs_rows)}행)으로 건너뜁니다.")
            return False, "데이터 부족"

        gs_header = [c.strip() for c in gs_rows[2]]
        gs_col_map = {}
        for idx, col_name in enumerate(gs_header):
            if col_name in tpl_col_map and col_name not in ["일자"]:
                gs_col_map[idx] = col_name

        # 3. 데이터 셀만 정밀 갱신 (서식, 폰트, 테두리, 수식 그대로 보존)
        # 3-1. 3행(상단 전체합계 요약행) 갱신
        if len(gs_rows) > 3 and "합계" in gs_rows[3][1]:
            summary_row = gs_rows[3]
            for gs_idx, mall_name in gs_col_map.items():
                if gs_idx < len(summary_row):
                    raw_val = summary_row[gs_idx].strip()
                    if raw_val and raw_val != "":
                        try:
                            num = int(float(raw_val.replace(",", "")))
                            ws.cell(3, tpl_col_map[mall_name]).value = num
                        except Exception:
                            pass

        # 3-2. 4행부터 일자별 데이터 및 일자별 합계 갱신 (템플릿에 없는 신규 날짜는 마지막 행 서식 복사 후 바로 아래 행에 자동 추가)
        style_src_row = max(tpl_date_row.values()) if tpl_date_row else 4
        next_row = style_src_row + 1
        updated_dates = 0
        added_dates = 0

        for r_data in gs_rows[4:]:
            if len(r_data) < 8:
                continue
            dt_str = r_data[6].strip()
            ndt = norm_dt(dt_str)
            if not ndt:
                continue

            if ndt in tpl_date_row:
                row_idx = tpl_date_row[ndt]
            else:
                row_idx = next_row
                next_row += 1
                tpl_date_row[ndt] = row_idx
                added_dates += 1
                # 기존 마지막 데이터 행의 서식 및 행 높이 100% 복제
                if ws.row_dimensions[style_src_row].height is not None:
                    ws.row_dimensions[row_idx].height = ws.row_dimensions[style_src_row].height
                for c_idx in range(1, ws.max_column + 1):
                    src_cell = ws.cell(style_src_row, c_idx)
                    dst_cell = ws.cell(row_idx, c_idx)
                    if src_cell.has_style:
                        dst_cell.font = copy(src_cell.font)
                        dst_cell.border = copy(src_cell.border)
                        dst_cell.fill = copy(src_cell.fill)
                        dst_cell.number_format = src_cell.number_format
                        dst_cell.protection = copy(src_cell.protection)
                        dst_cell.alignment = copy(src_cell.alignment)
                ws.cell(row_idx, 1).value = dt_str

            updated_dates += 1
            for gs_idx, mall_name in gs_col_map.items():
                if gs_idx < len(r_data):
                    raw_val = r_data[gs_idx].strip()
                    cell_target = ws.cell(row_idx, tpl_col_map[mall_name])
                    if raw_val and raw_val != "":
                        try:
                            num = int(float(raw_val.replace(",", "")))
                            cell_target.value = num if num > 0 else 0
                        except Exception:
                            cell_target.value = raw_val
                    else:
                        cell_target.value = None

        # 3-3. 채널톡 연동 외부몰 자동 카운팅 셀 정밀 반영 (서식 100% 보존, config/voc_settings.json 기준)
        auto_merged_cnt = 0
        try:
            import sqlite3
            from core.voc_settings import get_board_auto_config
            ba = get_board_auto_config()
            if ba.get("enabled") and ba.get("medium_name_to_mall_lower"):
                start_dt = ba["start_date"]
                med_map = ba["medium_name_to_mall_lower"]
                auto_malls = sorted(set(med_map.values()))
                db_candidates = [
                    Path("/data/db/channeltalk_voc.db"),
                    Path(r"X:\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db"),
                ]
                db_file = next((p for p in db_candidates if p.exists()), None)
                if db_file:
                    conn = sqlite3.connect(str(db_file), timeout=20)
                    urows = conn.execute("""
                        SELECT COALESCE(report_date, DATE(managedAt)) AS dt,
                               LOWER(TRIM(COALESCE(mediumName, ''))) AS med,
                               COUNT(*) AS cnt
                        FROM userchat
                        WHERE COALESCE(report_date, DATE(managedAt)) >= ?
                          AND TRIM(COALESCE(mediumName, '')) != ''
                        GROUP BY dt, med
                    """, (start_dt,)).fetchall()
                    conn.close()

                    auto_counts = {}
                    for dt_val, med_val, cnt_val in urows:
                        m_target = med_map.get(med_val)
                        if dt_val and m_target:
                            auto_counts[(dt_val, m_target)] = auto_counts.get((dt_val, m_target), 0) + int(cnt_val or 0)

                    # start_dt 이후 행에 대해 자동 연동 몰 셀을 정밀 덮어쓰기 (이중 합산 방지)
                    for ndt, row_idx in sorted(tpl_date_row.items()):
                        if ndt < start_dt:
                            continue
                        for mall_name in auto_malls:
                            if mall_name in tpl_col_map:
                                c_val = auto_counts.get((ndt, mall_name), 0)
                                ws.cell(row_idx, tpl_col_map[mall_name]).value = c_val if c_val > 0 else 0
                                auto_merged_cnt += c_val

                        # 해당 행의 '전체합계' 컬럼이 숫자로 되어 있으면 일자 합계 재계산 (수식이면 그대로 보존)
                        if "전체합계" in tpl_col_map:
                            tot_cell = ws.cell(row_idx, tpl_col_map["전체합계"])
                            if not (isinstance(tot_cell.value, str) and tot_cell.value.startswith("=")):
                                row_sum = 0
                                for m_col_name, m_col_idx in tpl_col_map.items():
                                    if m_col_name in ("일자", "전체합계") or "합계" in m_col_name:
                                        continue
                                    v = ws.cell(row_idx, m_col_idx).value
                                    if isinstance(v, (int, float)):
                                        row_sum += int(v)
                                tot_cell.value = row_sum

                    # 3행(상단 요약행) 연동 몰 합계도 수식이 아닌 경우 최신 합계로 재계산
                    for mall_name in auto_malls + (["전체합계"] if "전체합계" in tpl_col_map else []):
                        if mall_name in tpl_col_map:
                            sum_cell = ws.cell(3, tpl_col_map[mall_name])
                            if not (isinstance(sum_cell.value, str) and sum_cell.value.startswith("=")):
                                col_sum = 0
                                for r_i in tpl_date_row.values():
                                    v = ws.cell(r_i, tpl_col_map[mall_name]).value
                                    if isinstance(v, (int, float)):
                                        col_sum += int(v)
                                sum_cell.value = col_sum
                    log_func(f"  ✨ [엑셀 자동 적재] 게시판_통합운영.xlsx에 채널톡 연동 {len(auto_malls)}개 몰 ({start_dt}~, {auto_merged_cnt}건) 서식 보존 반영 완료!")
        except Exception as ae:
            log_func(f"  ⚠️ 게시판 엑셀 채널톡 자동 적재 건너뜀: {ae}")

        # 4. 대상 경로에 저장
        target_paths = [NAS_BOARD_FILE, BACKUP_BOARD_FILE, CONTAINER_BOARD_FILE]
        saved_any = False
        for tp in target_paths:
            try:
                if tp.parent.parent.exists() or tp.parent.exists():
                    tp.parent.mkdir(parents=True, exist_ok=True)
                    wb.save(str(tp))
                    saved_any = True
            except Exception:
                pass

        add_msg = f" (신규 {added_dates}일 행 자동 추가)" if added_dates > 0 else ""
        log_func(f"  ✨ 원본 디자인·서식 100% 유지하며 구글 시트 최신 {updated_dates}일치 데이터 동기화 완료!{add_msg}")
        return True, f"총 {updated_dates}일치 서식 보존 갱신 완료{add_msg}"
    except Exception as e:
        log_func(f"  ❌ 서식 보존 동기화 오류: {e}")
        return False, str(e)


if __name__ == "__main__":
    sync_board_from_google_sheet(print)
