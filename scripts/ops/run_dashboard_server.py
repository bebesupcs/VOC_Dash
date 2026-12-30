# -*- coding: utf-8 -*-
"""
run_dashboard_server.py
베베숲 VOC 대시보드 항시 가동 웹 서버 (포트 8080)
- 로컬 (http://localhost:8080)
- 사내 네트워크 (http://192.168.0.24:8080) 동시 지원
"""

import http.server
import json
import os
from pathlib import Path
import socketserver
import sys
import threading
from datetime import datetime

# 콘솔 UTF-8 출력 보장
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

# Docker(Linux root) 환경에서 생성되는 DB/JSON/캐시 파일이 Windows SMB 담당자 PC에서도
# 자유롭게 수정·삭제될 수 있도록 umask(0) 및 /data/db 권한 개방
def ensure_shared_permissions():
    if os.name == "nt":
        return
    try:
        os.umask(0)
    except Exception:
        pass
    for target_dir in ["/data/db", str(Path(__file__).resolve().parent.parent.parent / "dashboard")]:
        try:
            if os.path.isdir(target_dir):
                os.chmod(target_dir, 0o777)
                for fn in os.listdir(target_dir):
                    fp = os.path.join(target_dir, fn)
                    try:
                        if os.path.isfile(fp):
                            os.chmod(fp, 0o666)
                    except Exception:
                        pass
        except Exception:
            pass

ensure_shared_permissions()

import socket

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "192.168.0.22"

import shutil

PORT = 8080
_CORE_DIR = Path(__file__).resolve().parent.parent / "core"
if str(_CORE_DIR) not in sys.path:
    sys.path.insert(0, str(_CORE_DIR))
from voc_paths import BASE_DIR as PROJECT_ROOT, DASHBOARD_DIR
DIRECTORY = str(DASHBOARD_DIR)

import employee_auth

import importlib


if os.name == "nt":
    CLOUDFLARED_BIN = PROJECT_ROOT / "tools" / "cloudflared.exe"
else:
    bin_path = Path("/usr/local/bin/cloudflared")
    if bin_path.exists():
        CLOUDFLARED_BIN = bin_path
    elif shutil.which("cloudflared"):
        CLOUDFLARED_BIN = Path(shutil.which("cloudflared"))
    else:
        CLOUDFLARED_BIN = Path("/usr/local/bin/cloudflared")

sync_lock = threading.Lock()
sync_status = {
    "is_syncing": False,
    "last_synced": None,
    "last_result": None
}

tunnel_info = {
    "url": None,
    "proc": None
}

import time
last_gdrive_sync_time = 0
gdrive_sync_lock = threading.Lock()

def bg_sync_gdrive():
    global last_gdrive_sync_time
    with gdrive_sync_lock:
        now = time.time()
        if now - last_gdrive_sync_time < 120:  # 최소 2분 주기 쓰로틀링
            return
        last_gdrive_sync_time = now
        # 1. 클레임 사진 구글 드라이브 백그라운드 동기화
        try:
            sys.path.append(str(Path(__file__).resolve().parent))
            import sync_gdrive_photos
            importlib.reload(sync_gdrive_photos)
            sync_gdrive_photos.sync_claim_photos_from_gdrive(quiet=True)
        except Exception:
            pass

        # 2. 게시판 구글 시트 수기접수 & 채널톡 API(최근 3일) 통합 데이터 백그라운드 자동 갱신
        try:
            sys.path.append(str(Path(__file__).resolve().parent))
            import fast_unified_sync
            importlib.reload(fast_unified_sync)
            fast_unified_sync.run_fast_patch(sync_api=True, api_days=3)
        except Exception:
            pass

def start_gdrive_auto_sync(interval_seconds=1800):
    def _worker():
        time.sleep(3)
        while True:
            try:
                bg_sync_gdrive()
            except Exception:
                pass
            time.sleep(interval_seconds)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


def start_weekly_briefing_scheduler(to_email="cx@bebesup.co.kr", target_weekday=2, target_hour=16, target_minute=0):
    """config/voc_settings.json의 weekly_briefing 설정에 따라 매주 직전 마감 주차 VOC 브리핑 메일 자동 발송"""
    def _worker():
        state_file = PROJECT_ROOT / "logs" / "last_briefing_sent.json"
        state_file.parent.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                cur_enabled = True
                cur_to = to_email
                cur_wd = target_weekday
                cur_h = target_hour
                cur_m = target_minute
                try:
                    from core.voc_settings import get_briefing_schedule
                    sched = get_briefing_schedule()
                    cur_enabled = sched["enabled"]
                    cur_to = sched["to_email"]
                    cur_wd = sched["send_weekday"]
                    cur_h = sched["send_hour"]
                    cur_m = sched["send_minute"]
                except Exception:
                    pass

                now = datetime.now()
                today_key = now.strftime("%Y-%m-%d")
                if cur_enabled and now.weekday() == cur_wd and now.hour == cur_h and now.minute == cur_m:
                    already_sent = False
                    if state_file.exists():
                        try:
                            st = json.loads(state_file.read_text(encoding="utf-8"))
                            if st.get("last_sent_date") == today_key:
                                already_sent = True
                        except Exception:
                            pass
                    if not already_sent:
                        print(f"[SCHEDULER] 정기 주간 VOC 브리핑 자동 발송 시작 -> {cur_to}")
                        sys.path.append(str(Path(__file__).resolve().parent))
                        import send_weekly_briefing
                        importlib.reload(send_weekly_briefing)
                        ok = send_weekly_briefing.send_weekly_briefing_email(cur_to, week_key="auto", attach_pdf=True)
                        if ok:
                            state_file.write_text(json.dumps({
                                "last_sent_date": today_key,
                                "sent_at": now.strftime("%Y-%m-%d %H:%M:%S"),
                                "to": cur_to
                            }, ensure_ascii=False, indent=2), encoding="utf-8")
                            print(f"[SCHEDULER] 정기 주간 VOC 브리핑 자동 발송 완료 -> {cur_to}")
            except Exception as e:
                print(f"[SCHEDULER] 주간 브리핑 스케줄러 오류: {e}")
            time.sleep(30)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()

class CustomHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)

    def end_headers(self):
        # 캐시 방지 및 사내망 접속 CORS 허용
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        clean_path = self.path.split("?")[0].rstrip("/")
        if clean_path == "/api/sync/status":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps(sync_status, ensure_ascii=False).encode("utf-8"))
            return
        elif clean_path == "/api/sync":
            self.handle_sync_request()
            return
        elif clean_path == "/api/export_report_excel":
            from urllib.parse import parse_qs, urlparse
            query_params = parse_qs(urlparse(self.path).query)
            target_period = query_params.get("period", [None])[0]
            inc_m = query_params.get("includeMissed", query_params.get("include_missed", ["0"]))[0]
            include_missed = inc_m in ["1", "true", "True"]
            self.handle_export_excel(target_period, include_missed=include_missed)
            return
        elif clean_path == "/api/export_report_pdf":
            from urllib.parse import parse_qs, urlparse
            query_params = parse_qs(urlparse(self.path).query)
            target_period = query_params.get("period", [None])[0]
            target_mode = query_params.get("mode", ["weekly"])[0]
            risk_enabled = query_params.get("riskEnabled", ["0"])[0] in ("1", "true", "True")
            out_format = query_params.get("format", ["pdf"])[0].lower()
            self.handle_export_pdf(target_period, target_mode=target_mode, risk_enabled=risk_enabled, out_format=out_format)
            return
        elif clean_path == "/api/claim_photos":
            from urllib.parse import parse_qs, urlparse
            query_params = parse_qs(urlparse(self.path).query)
            target_week = query_params.get("week", [None])[0]
            self.handle_claim_photos_list(target_week)
            return
        elif clean_path == "/api/claim_photos/image":
            from urllib.parse import parse_qs, urlparse, unquote
            query_params = parse_qs(urlparse(self.path).query)
            folder = unquote(query_params.get("folder", [""])[0])
            file_name = unquote(query_params.get("file", [""])[0])
            target_year = query_params.get("year", [None])[0]
            is_thumb = query_params.get("thumb", ["0"])[0] in ("1", "true", "True")
            self.handle_claim_photo_file(folder, file_name, is_thumb=is_thumb, target_year=target_year)
            return
        elif clean_path == "/api/compensation_overrides":
            self.handle_get_compensation_overrides()
            return
        elif clean_path == "/api/cat_insights":
            self.handle_get_cat_insights()
            return
        elif clean_path == "/api/memos":
            self.handle_get_memos()
            return
        elif clean_path == "/api/sync_gdrive_photos":
            try:
                sys.path.append(str(Path(__file__).resolve().parent))
                import sync_gdrive_photos
                importlib.reload(sync_gdrive_photos)
                ok, msg = sync_gdrive_photos.sync_claim_photos_from_gdrive(quiet=True)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": ok, "message": msg}, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": False, "message": str(e)}, ensure_ascii=False).encode("utf-8"))
            return
        elif clean_path == "/api/server_info":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            cur_ip = get_local_ip()
            tun_url = tunnel_info.get("url")
            if not tun_url:
                url_file = Path(DIRECTORY) / "public_url.txt"
                if url_file.exists():
                    try:
                        tun_url = url_file.read_text(encoding="utf-8").strip()
                    except Exception:
                        pass
            info = {
                "local": f"http://localhost:{PORT}",
                "network": "http://192.168.0.12:8080",
                "ddns": "http://bebesup-voc.synology.me:8080",
                "tunnel": "http://bebesup-voc.synology.me:8080"
            }
            self.wfile.write(json.dumps(info, ensure_ascii=False).encode("utf-8"))
            return
        elif clean_path == "/api/audit_logs":
            self.handle_get_audit_logs()
            return
        elif clean_path == "/api/employees":
            self.handle_get_employees()
            return
        elif clean_path == "/api/channeltalk/survey-lookup":
            try:
                from urllib.parse import urlparse, parse_qs
                qs = parse_qs(urlparse(self.path).query)
                uid_key = (qs.get("uid") or [""])[0].strip()
                scripts_dir = str(Path(__file__).resolve().parent)
                if scripts_dir not in sys.path:
                    sys.path.insert(0, scripts_dir)
                import sync_survey_keys
                res = sync_survey_keys.lookup_survey_key(uid_key)
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(json.dumps(res, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))
            return
        # 정적 파일(.js, .json, .html, .css) 초고속 GZIP 압축 스트리밍 (54MB -> 5.8MB, 외부 접속 10배 가속)
        accept_encoding = self.headers.get("Accept-Encoding", "")
        if "gzip" in accept_encoding:
            rel_path = clean_path.lstrip("/")
            if not rel_path:
                rel_path = "index.html"
            file_path = Path(DIRECTORY) / rel_path
            if file_path.is_file() and file_path.suffix.lower() in [".js", ".json", ".html", ".css"]:
                gz_cache = file_path.parent / f"{file_path.name}.gz"
                try:
                    mtime = file_path.stat().st_mtime
                    if not gz_cache.exists() or gz_cache.stat().st_mtime < mtime:
                        import gzip
                        with open(file_path, "rb") as f_in, gzip.open(gz_cache, "wb", compresslevel=6) as f_out:
                            f_out.write(f_in.read())
                    if gz_cache.exists():
                        self.send_response(200)
                        mime_map = {
                            ".js": "application/javascript; charset=utf-8",
                            ".json": "application/json; charset=utf-8",
                            ".html": "text/html; charset=utf-8",
                            ".css": "text/css; charset=utf-8",
                        }
                        self.send_header("Content-Type", mime_map.get(file_path.suffix.lower(), "application/octet-stream"))
                        self.send_header("Content-Encoding", "gzip")
                        self.send_header("Content-Length", str(gz_cache.stat().st_size))
                        self.end_headers()
                        with open(gz_cache, "rb") as gf:
                            self.wfile.write(gf.read())
                        return
                except Exception:
                    pass

        try:
            super().do_GET()
        except (ConnectionResetError, BrokenPipeError):
            pass

    def do_POST(self):
        clean_path = self.path.split("?")[0].rstrip("/")
        if clean_path in ["/api/sync", "/api/fast_sync"]:
            self.handle_sync_request()
            return
        elif clean_path == "/api/channeltalk/assign-survey-key":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            try:
                import sync_survey_keys as _ssk
                uid = _ssk.extract_user_id_from_webhook(body_data)
                if not uid:
                    res = {"ok": False, "error": "userId not found in webhook payload"}
                else:
                    res = _ssk.assign_survey_key_to_user(uid)
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps(res, ensure_ascii=False).encode("utf-8"))
            return
        elif clean_path == "/api/login":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_login(body_data)
            return
        elif clean_path == "/api/request_otp":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_request_otp(body_data)
            return
        elif clean_path == "/api/verify_otp":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_verify_otp(body_data)
            return
        elif clean_path == "/api/set_employee_role":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_set_employee_role(body_data)
            return
        elif clean_path == "/api/compensation_overrides":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_save_compensation_overrides(body_data)
            return
        elif clean_path == "/api/cat_insights":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_save_cat_insights(body_data)
            return
        elif clean_path == "/api/memos":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_save_memos(body_data)
            return
        elif clean_path == "/api/export_report_excel":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            target_period = body_data.get("period")
            memos = body_data.get("memos", [])
            insights = body_data.get("insights", {})
            user_info = body_data.get("user")
            include_missed = bool(body_data.get("includeMissed", False))
            self.handle_export_excel(target_period, memos=memos, insights=insights, user_info=user_info, include_missed=include_missed)
            return
        elif clean_path == "/api/audit_log":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            self.handle_record_audit_log(body_data)
            return
        elif clean_path == "/api/sync_employees":
            self.handle_sync_employees()
            return
        elif clean_path == "/api/send_weekly_briefing":
            content_length = int(self.headers.get("Content-Length", 0))
            body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
            body_data = {}
            if body_bytes:
                try:
                    body_data = json.loads(body_bytes.decode("utf-8"))
                except Exception:
                    pass
            to_email = (body_data.get("to") or "cx@bebesup.co.kr").strip()
            week_key = body_data.get("week") or "auto"
            try:
                sys.path.append(str(Path(__file__).resolve().parent))
                import send_weekly_briefing
                importlib.reload(send_weekly_briefing)
                ok = send_weekly_briefing.send_weekly_briefing_email(to_email, week_key=week_key, attach_pdf=True)
                self.send_response(200 if ok else 500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": ok, "to": to_email, "week": week_key}, ensure_ascii=False).encode("utf-8"))
            except Exception as e:
                self.send_response(500)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))
            return
        elif clean_path == "/api/restart_server":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True, "message": "Server restarting..."}, ensure_ascii=False).encode("utf-8"))
            threading.Timer(1.0, lambda: os._exit(0)).start()
            return
        elif clean_path == "/api/admin/search_chats":
            self.handle_admin_search_chats(self._read_json_body())
            return
        elif clean_path == "/api/admin/update_chat_tags":
            self.handle_admin_update_chat_tags(self._read_json_body())
            return
        elif clean_path == "/api/admin/delete_chat":
            self.handle_admin_delete_chat(self._read_json_body())
            return
        elif clean_path == "/api/admin/sql_query":
            self.handle_admin_sql_query(self._read_json_body())
            return
        elif clean_path == "/api/admin/rebuild_dashboard":
            self.handle_admin_rebuild_dashboard(self._read_json_body())
            return
    def handle_export_pdf(self, target_period=None, target_mode="weekly", risk_enabled=False, out_format="pdf"):
        try:
            import asyncio
            from playwright.async_api import async_playwright
            from urllib.parse import quote

            async def _gen():
                import math
                import shutil
                async with async_playwright() as p:
                    launch_args = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
                    browser = None
                    sys_chromium = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
                    if os.name != "nt" and sys_chromium:
                        browser = await p.chromium.launch(executable_path=sys_chromium, args=launch_args)
                    else:
                        try:
                            browser = await p.chromium.launch(channel="msedge", args=launch_args)
                        except Exception:
                            if sys_chromium:
                                browser = await p.chromium.launch(executable_path=sys_chromium, args=launch_args)
                            else:
                                browser = await p.chromium.launch(args=launch_args)

                    page = await browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    # @media print 재배치(줄바꿈/테두리 잘림)를 원천 차단하고 웹 화면 CSS 100% 그대로 유지!
                    await page.emulate_media(media="screen")
                    url = f"http://127.0.0.1:{PORT}/index.html?print=true"
                    await page.goto(url, wait_until="networkidle")
                    await page.wait_for_timeout(800)
                    t_period = target_period or ""
                    t_mode = target_mode or "weekly"
                    await page.evaluate(f"""async () => {{
                        try {{
                            const [catRes, memoRes] = await Promise.all([
                                fetch('/api/cat_insights'),
                                fetch('/api/memos')
                            ]);
                            if (catRes && catRes.ok) {{
                                const catData = await catRes.json();
                                if (catData && typeof catData === 'object') {{
                                    localStorage.setItem('voc_cat_insights_v2', JSON.stringify(catData));
                                }}
                            }}
                            if (memoRes && memoRes.ok) {{
                                const memoData = await memoRes.json();
                                if (memoData && typeof memoData === 'object') {{
                                    localStorage.setItem('voc_memo_v1', JSON.stringify(memoData));
                                }}
                            }}
                        }} catch (e) {{}}

                        const E = window.VOC_ENGINE || window.E;
                        const R = window.VOC_RENDER || {{}};
                        if (typeof switchView === 'function') switchView('report');
                        else if (R.switchView) R.switchView('report');

                        if (E) {{
                            if ('{t_mode}' && E.state) {{
                                E.state.mode = '{t_mode}';
                            }}
                            const tp = '{t_period}';
                            if (tp && tp !== 'None') {{
                                const list = E.getPeriodList();
                                const idx = list.findIndex(p => p.key === tp || p.label === tp);
                                if (idx !== -1) {{
                                    E.state.periodIndex = idx;
                                    const pSel = document.getElementById('periodSelect');
                                    if (pSel) pSel.value = String(idx);
                                }}
                            }}
                        }}
                        if (typeof reportRiskSectionEnabled !== 'undefined') {{
                            reportRiskSectionEnabled = {'true' if risk_enabled else 'false'};
                        }}
                        if (typeof renderReport === 'function') renderReport();
                        else if (R.renderReport) R.renderReport();
                        else if (window.renderReport) window.renderReport();
                    }}""")
                    await page.wait_for_timeout(600)

                    # PDF 추출 전용 정돈 CSS 주입: 버튼/사이드바/헤더/비활성 섹션만 숨기고 리포트 본문은 웹 화면 100% 그대로!
                    await page.evaluate(f"""() => {{
                        const riskOn = {'true' if risk_enabled else 'false'};
                        if (!riskOn) {{
                            const rSec = document.getElementById('reportRiskSection');
                            if (rSec) rSec.style.display = 'none';
                        }}
                        const memoSec = document.getElementById('reportMemoSection');
                        if (memoSec) {{
                            const memoItems = memoSec.querySelectorAll('.memo-card, [data-memo-id], li');
                            const hasText = memoSec.innerText && !memoSec.innerText.includes('등록된 코멘트가 없습니다');
                            if (memoItems.length === 0 && !hasText) {{
                                memoSec.style.display = 'none';
                            }}
                        }}
                        const style = document.createElement('style');
                        style.innerHTML = `
                            aside, #appSidebar, header, #authLoginPage, #periodControls,
                            #openSidebarBtn, #mobileActiveTabBadge, #toastContainer,
                            #reportActionButtons, #reportExportExcel, #reportExportPdf, #reportPrint,
                            .is-print-hidden, .pillar-comment-form, .delete-comment-btn, .add-comment-btn, .group\\\\/tip,
                            #dashboardView, #qualityView, #deliveryView, #serviceView, #channelView, #compensationView,
                            main > p.text-center {{
                                display: none !important;
                            }}
                            html, body {{
                                margin: 0 !important;
                                padding: 0 !important;
                                background: #ffffff !important;
                                overflow: visible !important;
                                height: auto !important;
                            }}
                            main {{
                                margin: 0 !important;
                                padding: 0 !important;
                                max-width: none !important;
                                width: 100% !important;
                            }}
                            #reportView {{
                                display: block !important;
                                margin: 0 !important;
                                padding: 18px !important;
                                background: #ffffff !important;
                                width: fit-content !important;
                            }}
                            #reportView article {{
                                width: 1120px !important;
                                max-width: 1120px !important;
                                min-width: 1120px !important;
                                margin: 0 !important;
                                box-shadow: none !important;
                                border: none !important;
                            }}
                        `;
                        document.head.appendChild(style);
                        window.dispatchEvent(new Event('resize'));
                        if (typeof Chart !== 'undefined') {{
                            for (let id in Chart.instances) {{
                                Chart.instances[id].resize();
                            }}
                        }}
                    }}""")
                    await page.wait_for_timeout(600)

                    article = await page.wait_for_selector("#reportView article")
                    if out_format == "png":
                        png_bytes = await article.screenshot(type="png")
                        await browser.close()
                        return png_bytes

                    box = await article.bounding_box()
                    pdf_w = math.ceil((box["width"] if box else 1120) + 36)
                    pdf_h = math.ceil((box["height"] if box else 1300) + 36)

                    # 100% 순수 벡터 PDF 생성 (화면 크기 1:1 매핑, 은은한 18px 여백, 단 1페이지!)
                    pdf_bytes = await page.pdf(
                        width=f"{pdf_w}px",
                        height=f"{pdf_h}px",
                        print_background=True,
                        margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                        page_ranges="1"
                    )
                    await browser.close()
                    return pdf_bytes

            out_data = asyncio.run(_gen())
            safe_p = (target_period or "리포트").replace("/", "_").replace(":", "_").replace(" ", "_")
            if out_format == "png":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(out_data)))
                self.end_headers()
                self.wfile.write(out_data)
                return

            filename = f"[베베숲]_VOC_분석_종합리포트_{safe_p}.pdf"

            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'attachment; filename="{quote(filename)}"; filename*=UTF-8\'\'{quote(filename)}')
            self.send_header("Content-Length", str(len(out_data)))
            self.end_headers()
            self.wfile.write(out_data)
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"error": f"PDF 생성 실패: {str(e)}"}, ensure_ascii=False).encode("utf-8"))

    def handle_export_excel(self, target_period, memos=None, insights=None, user_info=None, include_missed=False):
        from urllib.parse import quote
        u = user_info or {}
        if u.get("role") != "admin":
            self.send_response(403)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "엑셀 다운로드는 관리자(CX팀) 전용 기능입니다."}, ensure_ascii=False).encode("utf-8"))
            return

        try:
            client_ip = self.get_client_ip()
            user_agent = self.headers.get("User-Agent", "")[:100]
            mode_desc = "채널톡공식_부재포함" if include_missed else "순수실통화"
            employee_auth.record_audit_log({
                "action": "EXCEL_DOWNLOAD",
                "username": u.get("username", "anonymous"),
                "name": u.get("name", ""),
                "dept": u.get("dept", ""),
                "role": u.get("role", "user"),
                "target": f"VOC 분석종합리포트 엑셀_{target_period or 'latest'}_{mode_desc}",
                "ip": client_ip,
                "user_agent": user_agent
            }, PROJECT_ROOT)
        except Exception:
            pass

        try:
            sys.path.append(str(Path(__file__).resolve().parent))
            import importlib
            import generate_report_excel
            importlib.reload(generate_report_excel)
            excel_bytes, period_disp = generate_report_excel.generate_report_excel_bytes(
                target_period, memos=memos, insights=insights, include_missed=include_missed
            )
            
            safe_name = period_disp.replace(" ", "_").replace("(", "").replace(")", "")
            mode_tag_ascii = "_with_missed" if include_missed else "_pure_calls"
            mode_tag_utf8 = "_부재포함" if include_missed else "_실통화"
            filename_ascii = f"VOC_report_{target_period or 'latest'}{mode_tag_ascii}.xlsx"
            filename_utf8 = f"[CX팀]_VOC_분석종합리포트_{safe_name}{mode_tag_utf8}.xlsx"
            encoded_utf8 = quote(filename_utf8)

            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", f'attachment; filename="{filename_ascii}"; filename*=UTF-8\'\'{encoded_utf8}')
            self.send_header("Content-Length", str(len(excel_bytes)))
            self.end_headers()
            self.wfile.write(excel_bytes)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"success": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))

    def handle_claim_photos_list(self, target_week):
        try:
            sys.path.append(str(Path(__file__).resolve().parent))
            import importlib
            import generate_report_excel
            importlib.reload(generate_report_excel)
            res = generate_report_excel.get_claim_photos_for_period(target_week)
            # 해당 기간 사진이 0건이고 최근 3분간 구글 드라이브 동기화를 안 했다면 백그라운드 자동 동기화 트리거
            if not res.get("photos") and (time.time() - last_gdrive_sync_time > 180):
                threading.Thread(target=bg_sync_gdrive, daemon=True).start()

            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(json.dumps(res, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e), "photos": []}, ensure_ascii=False).encode("utf-8"))

    def handle_claim_photo_file(self, folder, file_name, is_thumb=False, target_year=None):
        try:
            sys.path.append(str(Path(__file__).resolve().parent))
            import importlib
            import generate_report_excel
            importlib.reload(generate_report_excel)
            img_bytes, mime = generate_report_excel.read_claim_photo_bytes(folder, file_name, is_thumb=is_thumb, target_year=target_year)
            if not img_bytes:
                self.send_error(404, "Photo Not Found")
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(img_bytes)))
            self.send_header("Cache-Control", "public, max-age=604800, immutable")
            self.end_headers()
            self.wfile.write(img_bytes)
        except Exception as e:
            try:
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"Server Error: {str(e)}".encode("utf-8"))
            except Exception:
                pass

    def handle_sync_request(self):
        if sync_status["is_syncing"]:
            self.send_response(429)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"success": False, "error": "동기화 작업이 이미 진행 중입니다."}, ensure_ascii=False).encode("utf-8"))
            return

        with sync_lock:
            sync_status["is_syncing"] = True
            try:
                sys.path.append(str(Path(__file__).resolve().parent))
                import importlib
                import fast_unified_sync
                importlib.reload(fast_unified_sync)
                result = fast_unified_sync.run_fast_patch(sync_api=True, api_days=7)
                sync_status["last_synced"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                sync_status["last_result"] = result
            except Exception as e:
                result = {"success": False, "error": str(e)}
                sync_status["last_result"] = result
            finally:
                sync_status["is_syncing"] = False

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))

    def handle_get_compensation_overrides(self):
        ov_file = Path(DIRECTORY) / "compensation_overrides.json"
        data = {"excluded_ids": [], "manual_additions": []}
        if ov_file.exists():
            try:
                with open(ov_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def handle_save_compensation_overrides(self, payload):
        ov_file = Path(DIRECTORY) / "compensation_overrides.json"
        try:
            with open(ov_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))

    def handle_get_cat_insights(self):
        ins_file = Path(DIRECTORY) / "voc_cat_insights.json"
        data = {}
        if ins_file.exists():
            try:
                with open(ins_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def handle_save_cat_insights(self, payload):
        ins_file = Path(DIRECTORY) / "voc_cat_insights.json"
        try:
            with open(ins_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))

    def handle_get_memos(self):
        memo_file = Path(DIRECTORY) / "voc_memos.json"
        data = {}
        if memo_file.exists():
            try:
                with open(memo_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def handle_save_memos(self, payload):
        memo_file = Path(DIRECTORY) / "voc_memos.json"
        try:
            with open(memo_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": True}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False).encode("utf-8"))

    def get_client_ip(self):
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def handle_login(self, body_data):
        username = (body_data.get("username") or "").strip()
        password = (body_data.get("password") or "").strip()

        result = employee_auth.authenticate(username, password, PROJECT_ROOT)
        if result.get("success"):
            client_ip = self.get_client_ip()
            user_agent = self.headers.get("User-Agent", "")[:100]
            employee_auth.record_audit_log({
                "action": "LOGIN",
                "username": result.get("username"),
                "name": result.get("name"),
                "dept": result.get("dept"),
                "role": result.get("role"),
                "target": "대시보드 로그인",
                "ip": client_ip,
                "user_agent": user_agent
            }, PROJECT_ROOT)

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))

    def handle_request_otp(self, body_data):
        email = (body_data.get("email") or body_data.get("username") or "").strip()
        try:
            importlib.reload(employee_auth)
        except Exception:
            pass
        result = employee_auth.request_otp(email, PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))

    def handle_verify_otp(self, body_data):
        email = (body_data.get("email") or body_data.get("username") or "").strip()
        code = (body_data.get("code") or body_data.get("password") or "").strip()
        result = employee_auth.verify_otp(email, code, PROJECT_ROOT)
        if result.get("success"):
            client_ip = self.get_client_ip()
            user_agent = self.headers.get("User-Agent", "")[:100]
            employee_auth.record_audit_log({
                "action": "LOGIN",
                "username": result.get("username"),
                "name": result.get("name"),
                "dept": result.get("dept"),
                "role": result.get("role"),
                "target": "회사 이메일 인증번호(OTP) 로그인 성공",
                "ip": client_ip,
                "user_agent": user_agent
            }, PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))

    def handle_set_employee_role(self, body_data):
        email = body_data.get("email")
        role = body_data.get("role")
        admin_user = body_data.get("admin_user") or {}
        res = employee_auth.set_employee_role(email, role, PROJECT_ROOT)
        if res.get("success"):
            client_ip = self.get_client_ip()
            user_agent = self.headers.get("User-Agent", "")[:100]
            employee_auth.record_audit_log({
                "action": "ADMIN_ROLE_CHANGE",
                "username": admin_user.get("username", "admin"),
                "name": admin_user.get("name", ""),
                "dept": admin_user.get("dept", "CX팀"),
                "role": "admin",
                "target": f"권한 변경: {email} -> {role}",
                "detail": f"{email} 계정 권한이 '{role}'(으)로 변경됨",
                "ip": client_ip,
                "user_agent": user_agent
            }, PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(res, ensure_ascii=False).encode("utf-8"))

    def handle_record_audit_log(self, body_data):
        body_data["ip"] = self.get_client_ip()
        body_data["user_agent"] = self.headers.get("User-Agent", "")[:100]
        record = employee_auth.record_audit_log(body_data, PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "record": record}, ensure_ascii=False).encode("utf-8"))

    def handle_get_audit_logs(self):
        logs = employee_auth.get_recent_audit_logs(PROJECT_ROOT, limit=200)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "logs": logs}, ensure_ascii=False).encode("utf-8"))

    def handle_get_employees(self):
        data = employee_auth.load_all_accounts(PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "employees": data.get("employees", [])}, ensure_ascii=False).encode("utf-8"))

    def handle_sync_employees(self):
        emps = employee_auth.fetch_and_cache_employees(PROJECT_ROOT)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, "count": len(emps)}, ensure_ascii=False).encode("utf-8"))

    # ==========================================================
    # 관리자 전용 DB · 상담 관리 및 SQL 콘솔 API
    # ==========================================================
    def _send_json(self, status_code, payload):
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))

    def _read_json_body(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
        if not body_bytes:
            return {}
        try:
            return json.loads(body_bytes.decode("utf-8"))
        except Exception:
            return {}

    def _verify_admin_user(self, body_data):
        admin_user = body_data.get("admin_user") or {}
        ident = (admin_user.get("username") or admin_user.get("id") or "").strip()
        if not ident:
            self._send_json(403, {"ok": False, "error": "관리자(admin) 인증 정보가 없습니다."})
            return None
        found = employee_auth.find_employee(ident, PROJECT_ROOT)
        if not found or found.get("role") != "admin":
            self._send_json(403, {"ok": False, "error": "관리자(admin) 권한이 필요합니다."})
            return None
        return found

    def _get_live_db_path(self):
        from voc_paths import get_default_db_path
        db_path = get_default_db_path()
        if not db_path.exists():
            fallback = Path(r"D:\VOC_SHARE\11. VOC, CCM 자료 등\1. VOC 불만접수현황\db\channeltalk_voc.db")
            if fallback.exists():
                return fallback
        return db_path

    def _audit_admin_db(self, admin_found, action, target, detail):
        try:
            employee_auth.record_audit_log({
                "action": action,
                "username": admin_found.get("username", "admin"),
                "name": admin_found.get("name", ""),
                "dept": admin_found.get("dept", "CX팀"),
                "role": "admin",
                "target": str(target)[:200],
                "detail": str(detail)[:500],
                "ip": self.get_client_ip(),
                "user_agent": self.headers.get("User-Agent", "")[:100]
            }, PROJECT_ROOT)
        except Exception:
            pass

    def handle_admin_search_chats(self, body_data):
        admin_found = self._verify_admin_user(body_data)
        if not admin_found:
            return
        import sqlite3
        q = str(body_data.get("q") or "").strip()
        limit = min(max(int(body_data.get("limit") or 50), 1), 100)
        db_path = self._get_live_db_path()
        if not db_path.exists():
            self._send_json(500, {"ok": False, "error": f"DB 파일을 찾을 수 없습니다: {db_path}"})
            return
        try:
            conn = sqlite3.connect(str(db_path), timeout=15)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            if q:
                like = f"%{q}%"
                sql = """
                    SELECT u.id, u.managedAt, u.report_date, u.week, u.name, u.tags, u.journey,
                           u.mediumName, u.direction, u.__source_file,
                           d.product_name, d.mall_name, d.customer_issue
                    FROM userchat u
                    LEFT JOIN userchat_description d ON u.id = d.id
                    WHERE u.id LIKE ?
                       OR u.name LIKE ?
                       OR u.tags LIKE ?
                       OR u.report_date LIKE ?
                       OR u.managedAt LIKE ?
                       OR d.product_name LIKE ?
                       OR d.customer_issue LIKE ?
                    ORDER BY COALESCE(u.managedAt, u.report_date, '') DESC
                    LIMIT ?
                """
                rows = [dict(r) for r in cur.execute(sql, (like, like, like, like, like, like, like, limit)).fetchall()]
            else:
                sql = """
                    SELECT u.id, u.managedAt, u.report_date, u.week, u.name, u.tags, u.journey,
                           u.mediumName, u.direction, u.__source_file,
                           d.product_name, d.mall_name, d.customer_issue
                    FROM userchat u
                    LEFT JOIN userchat_description d ON u.id = d.id
                    ORDER BY COALESCE(u.managedAt, u.report_date, '') DESC
                    LIMIT ?
                """
                rows = [dict(r) for r in cur.execute(sql, (limit,)).fetchall()]
            conn.close()
            self._send_json(200, {"ok": True, "rows": rows, "count": len(rows), "db_path": str(db_path)})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": f"상담 조회 오류: {e}"})

    def handle_admin_update_chat_tags(self, body_data):
        admin_found = self._verify_admin_user(body_data)
        if not admin_found:
            return
        import sqlite3
        chat_id = str(body_data.get("id") or "").strip()
        new_tags = str(body_data.get("tags") or "").strip()
        if not chat_id:
            self._send_json(400, {"ok": False, "error": "상담 ID가 필요합니다."})
            return
        db_path = self._get_live_db_path()
        try:
            conn = sqlite3.connect(str(db_path), timeout=15)
            cur = conn.cursor()
            row = cur.execute("SELECT tags, journey FROM userchat WHERE id = ?", (chat_id,)).fetchone()
            if not row:
                conn.close()
                self._send_json(404, {"ok": False, "error": f"상담 ID({chat_id})를 찾을 수 없습니다."})
                return
            old_tags, old_journey = row[0] or "", row[1] or ""

            # 첫 번째 태그 기준으로 tag_a, tag_b, tag_c, journey 동기화
            first_tag = new_tags.split(",")[0].strip() if new_tags else ""
            parts = [p.strip() for p in first_tag.split("/")] if first_tag else []
            tag_a = parts[0] if len(parts) > 0 else ""
            tag_b = parts[1] if len(parts) > 1 else ""
            tag_c = parts[2] if len(parts) > 2 else ""
            new_journey = old_journey
            if first_tag:
                try:
                    tm = cur.execute("SELECT journey FROM tag_master WHERE full_tag = ? LIMIT 1", (first_tag,)).fetchone()
                    if tm and tm[0]:
                        new_journey = tm[0]
                except Exception:
                    pass

            cur.execute(
                "UPDATE userchat SET tags = ?, tag_a = ?, tag_b = ?, tag_c = ?, journey = ? WHERE id = ?",
                (new_tags, tag_a, tag_b, tag_c, new_journey, chat_id)
            )
            conn.commit()
            conn.close()

            self._audit_admin_db(
                admin_found,
                "ADMIN_DB_UPDATE_TAG",
                f"상담 태그 수정: {chat_id}",
                f"기존: [{old_tags}] -> 변경: [{new_tags}]"
            )
            self._send_json(200, {
                "ok": True,
                "id": chat_id,
                "old_tags": old_tags,
                "new_tags": new_tags,
                "journey": new_journey
            })
        except Exception as e:
            self._send_json(500, {"ok": False, "error": f"태그 수정 오류: {e}"})

    def handle_admin_delete_chat(self, body_data):
        admin_found = self._verify_admin_user(body_data)
        if not admin_found:
            return
        import sqlite3
        chat_id = str(body_data.get("id") or "").strip()
        if not chat_id:
            self._send_json(400, {"ok": False, "error": "삭제할 상담 ID가 필요합니다."})
            return
        db_path = self._get_live_db_path()
        try:
            conn = sqlite3.connect(str(db_path), timeout=15)
            cur = conn.cursor()
            meta = cur.execute("SELECT name, tags, report_date FROM userchat WHERE id = ?", (chat_id,)).fetchone()
            del_uc = cur.execute("DELETE FROM userchat WHERE id = ?", (chat_id,)).rowcount
            del_desc = cur.execute("DELETE FROM userchat_description WHERE id = ?", (chat_id,)).rowcount
            del_meet = cur.execute("DELETE FROM standard_meet WHERE user_chat_id = ?", (chat_id,)).rowcount
            conn.commit()
            conn.close()

            meta_str = f"고객={meta[0] or ''}, 날짜={meta[2] or ''}, 태그={meta[1] or ''}" if meta else "기존 userchat 없음"
            self._audit_admin_db(
                admin_found,
                "ADMIN_DB_DELETE_CHAT",
                f"상담 영구 삭제: {chat_id}",
                f"{meta_str} (userchat:{del_uc}, desc:{del_desc}, meet:{del_meet})"
            )
            self._send_json(200, {
                "ok": True,
                "id": chat_id,
                "deleted": {"userchat": del_uc, "userchat_description": del_desc, "standard_meet": del_meet}
            })
        except Exception as e:
            self._send_json(500, {"ok": False, "error": f"상담 삭제 오류: {e}"})

    def handle_admin_sql_query(self, body_data):
        admin_found = self._verify_admin_user(body_data)
        if not admin_found:
            return
        import re
        import sqlite3
        raw_sql = str(body_data.get("sql") or "").strip()
        if not raw_sql:
            self._send_json(400, {"ok": False, "error": "실행할 SQL 쿼리를 입력해주세요."})
            return

        # 끝 세미콜론 제거 후 다중 구문(;) 차단 (문자열 리터럴 내부 제외)
        sql = raw_sql.rstrip(";").strip()
        stripped_quotes = re.sub(r"'([^']|'')*'", "''", sql)
        if ";" in stripped_quotes:
            self._send_json(400, {"ok": False, "error": "안전장치: 한 번에 하나의 SQL 문만 실행할 수 있습니다."})
            return

        # 선행 주석 제거 후 첫 키워드 추출
        no_comments = re.sub(r"^\s*(--[^\n]*\n|/\*[\s\S]*?\*/\s*)+", "", sql).strip()
        first_match = re.match(r"^([A-Za-z]+)", no_comments)
        first_kw = first_match.group(1).upper() if first_match else ""

        allowed_read = {"SELECT", "WITH", "PRAGMA", "EXPLAIN"}
        allowed_write = {"UPDATE", "DELETE", "INSERT"}
        forbidden_kw = {"DROP", "TRUNCATE", "ATTACH", "DETACH", "VACUUM", "ALTER", "REINDEX", "CREATE", "REPLACE"}

        if first_kw in forbidden_kw or first_kw not in (allowed_read | allowed_write):
            self._send_json(400, {
                "ok": False,
                "error": f"안전장치: '{first_kw or 'UNKNOWN'}' 구문은 허용되지 않습니다. (허용: SELECT, WITH, PRAGMA, EXPLAIN, UPDATE, DELETE, INSERT)"
            })
            return

        # PRAGMA 쓰기 금지 (PRAGMA xxx = yyy 형태 차단)
        if first_kw == "PRAGMA" and "=" in stripped_quotes:
            self._send_json(400, {"ok": False, "error": "안전장치: PRAGMA 설정 변경은 허용되지 않습니다. 조회용 PRAGMA만 가능합니다."})
            return

        # UPDATE / DELETE 시 WHERE 절 필수 검증
        if first_kw in {"UPDATE", "DELETE"}:
            if not re.search(r"\bWHERE\b", stripped_quotes, flags=re.IGNORECASE):
                self._send_json(400, {
                    "ok": False,
                    "error": f"안전장치: WHERE 조건이 없는 {first_kw} 문은 전체 데이터가 손상될 수 있어 차단되었습니다."
                })
                return

        db_path = self._get_live_db_path()
        try:
            conn = sqlite3.connect(str(db_path), timeout=15)
            cur = conn.cursor()
            cur.execute(sql)
            if first_kw in allowed_read:
                columns = [desc[0] for desc in (cur.description or [])]
                fetched = cur.fetchmany(201)
                truncated = len(fetched) > 200
                rows = [list(r) for r in fetched[:200]]
                conn.close()
                self._audit_admin_db(admin_found, "ADMIN_SQL_SELECT", f"SQL 조회 ({len(rows)}행)", sql[:400])
                self._send_json(200, {
                    "ok": True,
                    "type": "select",
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "truncated": truncated
                })
            else:
                affected = cur.rowcount
                conn.commit()
                conn.close()
                self._audit_admin_db(admin_found, "ADMIN_SQL_WRITE", f"SQL {first_kw} ({affected}행 영향)", sql[:400])
                self._send_json(200, {
                    "ok": True,
                    "type": "write",
                    "command": first_kw,
                    "rowcount": affected
                })
        except Exception as e:
            self._send_json(400, {"ok": False, "error": f"SQL 실행 오류: {e}"})

    def handle_admin_rebuild_dashboard(self, body_data):
        admin_found = self._verify_admin_user(body_data)
        if not admin_found:
            return
        if not sync_lock.acquire(blocking=False):
            self._send_json(409, {"ok": False, "error": "현재 다른 데이터 동기화가 진행 중입니다. 잠시 후 다시 시도해주세요."})
            return
        try:
            import gzip
            import export_dashboard_data
            importlib.reload(export_dashboard_data)
            db_path = self._get_live_db_path()
            export_dashboard_data.extract_dashboard_data(str(db_path), str(DASHBOARD_DIR))

            for fname in ("data.js", "data.json"):
                src = DASHBOARD_DIR / fname
                if src.exists():
                    with open(src, "rb") as f_in, gzip.open(str(src) + ".gz", "wb", compresslevel=6) as f_out:
                        shutil.copyfileobj(f_in, f_out)
            ensure_shared_permissions()

            self._audit_admin_db(
                admin_found,
                "ADMIN_DB_REBUILD_DASHBOARD",
                "대시보드 데이터 즉시 재추출",
                f"DB({db_path.name}) -> data.js/data.json + .gz 갱신 완료"
            )
            self._send_json(200, {"ok": True, "message": "대시보드 데이터(data.js / data.json)가 최신 DB 기준으로 갱신되었습니다."})
        except Exception as e:
            self._send_json(500, {"ok": False, "error": f"대시보드 재추출 오류: {e}"})
        finally:
            sync_lock.release()

    def log_message(self, format, *args):
        # 표준 로깅
        sys.stderr.write(f"[{self.log_date_time_string()}] {format % args}\n")

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except Exception as e:
            sys.stderr.write(f"[{datetime.now()}] Request error: {e}\n")

def start_cloudflare_tunnel():
    try:
        if not CLOUDFLARED_BIN.exists():
            print(f"[알림] cloudflared 실행 파일({CLOUDFLARED_BIN})이 없어 외부 터널은 생략하고 사내 웹서버를 가동합니다.")
            return
        import subprocess
        import re

        def _worker():
            import time
            url_file = Path(DIRECTORY) / "public_url.txt"
            
            # 1. 기존에 이미 떠 있는 터널 및 URL이 유효하면 그대로 재사용
            if url_file.exists():
                try:
                    existing_url = url_file.read_text(encoding="utf-8").strip()
                    if existing_url.startswith("https://"):
                        tunnel_info["url"] = existing_url
                        print("--------------------------------------------------")
                        print(f" ★ [기존 외부 공유 주소 유지 및 재사용] -> {existing_url}")
                        print("--------------------------------------------------")
                except Exception:
                    pass

            while True:
                # 이미 유효한 터널 프로세스가 실행 중인지 확인
                import urllib.request
                cur_url = tunnel_info.get("url")
                if cur_url:
                    try:
                        req = urllib.request.Request(cur_url, headers={"User-Agent": "HealthCheck"})
                        with urllib.request.urlopen(req, timeout=4) as res:
                            if res.status in (200, 302, 403, 404):
                                # 터널 정상 동작 중이면 대기
                                time.sleep(10)
                                continue
                    except Exception:
                        pass

                cmd = [str(CLOUDFLARED_BIN), "tunnel", "--url", f"http://localhost:{PORT}"]
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="ignore"
                    )
                    tunnel_info["proc"] = proc

                    for line in proc.stdout:
                        m = re.search(r'https://[a-zA-Z0-9-]+\.trycloudflare\.com', line)
                        if m:
                            tunnel_url = m.group(0)
                            tunnel_info["url"] = tunnel_url
                            print("--------------------------------------------------")
                            print(f" ★ [외부/모바일 공유 주소 발급 완료] -> {tunnel_url}")
                            print("--------------------------------------------------")
                            try:
                                with open(url_file, "w", encoding="utf-8") as f:
                                    f.write(tunnel_url + "\n")
                            except Exception:
                                pass
                    proc.wait()
                except Exception as e:
                    print(f"[경고] Cloudflare 터널 실행 실패: {e}")
                time.sleep(5)

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
    except Exception as e:
        print(f"[경고] Cloudflare 터널 초기화 실패: {e}")

def start_survey_key_poller(interval_seconds=20):
    """
    1) 진행 중 상담 고객의 profile.survey_key를 20초마다 자동 부여
    2) 5분마다 '설문발송완료' 고객 태그 부여일을 기록하고 30일 경과 시 자동 삭제
    """
    def _loop():
        time.sleep(5)
        tick = 0
        while True:
            try:
                scripts_dir = str(Path(__file__).resolve().parent)
                if scripts_dir not in sys.path:
                    sys.path.insert(0, scripts_dir)
                import sync_survey_keys
                res = sync_survey_keys.poll_open_chats_and_assign_keys(limit=50)
                if res.get("updated", 0) > 0:
                    print(f"[{datetime.now().strftime('%H:%M:%S')}] [survey_key 자동부여] 신규 {res['updated']}명 완료 (조회 {res.get('checked', 0)}명)")
                if tick % 15 == 0:
                    sres = sync_survey_keys.poll_open_chats_and_assign_keys(limit=50, state="snoozed")
                    if sres.get("updated", 0) > 0:
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] [survey_key 보류상담 부여] 신규 {sres['updated']}명 완료 (조회 {sres.get('checked', 0)}명)")
                    tres = sync_survey_keys.track_and_expire_survey_sent_tags(expire_days=30, limit=50)
                    if tres.get("newly_tracked", 0) > 0 or tres.get("expired_removed", 0) > 0:
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] [설문태그 30일 관리] 신규추적 {tres['newly_tracked']}명 / 만료삭제 {tres['expired_removed']}명 (누적 {tres['tracked_total']}명)")
                    nres = sync_survey_keys.poll_tally_sheet_and_notify_teamchat()
                    if nres.get("sent", 0) > 0:
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] [Tally 팀챗 알림] 만족도조사 채널 신규 {nres['sent']}건 발송 완료")
            except Exception as e:
                print(f"[경고] survey_key 폴러 오류: {e}")
            tick += 1
            time.sleep(interval_seconds)

    t = threading.Thread(target=_loop, daemon=True)
    t.start()
    print(f" [자동화] 채널톡 설문 난수키 자동부여({interval_seconds}초) + 설문완료태그 30일 자동해제 가동")


server_ref = {"httpd": None}


def start_code_hot_reloader(interval_seconds=10):
    """
    scripts/ 주요 서버 파일 변경 감지 시 NAS 컨테이너 재시작 없이 자동 반영:
    - sync_survey_keys.py 변경 -> 무중단 importlib.reload()
    - run_dashboard_server.py 변경 -> 문법 검증 후 안전 자동 재기동(os.execv)
    """
    import py_compile
    server_file = Path(__file__).resolve()
    helper_file = server_file.parent / "sync_survey_keys.py"
    watched = {}
    for p in (server_file, helper_file):
        try:
            watched[p] = p.stat().st_mtime if p.exists() else 0.0
        except Exception:
            watched[p] = 0.0

    def _watch():
        while True:
            time.sleep(interval_seconds)
            # 1) helper 모듈 무중단 리로드
            try:
                if helper_file.exists():
                    mt = helper_file.stat().st_mtime
                    if mt > watched.get(helper_file, 0.0) + 0.5:
                        time.sleep(1.5)
                        py_compile.compile(str(helper_file), doraise=True)
                        watched[helper_file] = helper_file.stat().st_mtime
                        if "sync_survey_keys" in sys.modules:
                            importlib.reload(sys.modules["sync_survey_keys"])
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] [핫 리로드] sync_survey_keys.py 무중단 반영 완료!")
            except Exception as e:
                print(f"[경고] sync_survey_keys.py 리로드 보류(문법/복사 중): {e}")

            # 2) 서버 본체 안전 자동 재기동
            try:
                if server_file.exists():
                    mt = server_file.stat().st_mtime
                    if mt > watched.get(server_file, 0.0) + 0.5:
                        time.sleep(2.0)
                        py_compile.compile(str(server_file), doraise=True)
                        print(f"[{datetime.now().strftime('%H:%M:%S')}] [핫 리로드] run_dashboard_server.py 변경 감지 -> 안전 자동 재기동!")
                        httpd = server_ref.get("httpd")
                        if httpd is not None:
                            try:
                                httpd.shutdown()
                                httpd.server_close()
                            except Exception:
                                pass
                        os.execv(sys.executable, [sys.executable] + sys.argv)
            except Exception as e:
                print(f"[경고] run_dashboard_server.py 자동 재기동 보류(문법/복사 중): {e}")

    t = threading.Thread(target=_watch, daemon=True)
    t.start()
    print(f" [자동화] 서버 코드 핫 리로드 감시 가동 ({interval_seconds}초 주기)")


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True

if __name__ == "__main__":
    os.chdir(DIRECTORY)
    start_cloudflare_tunnel()
    start_gdrive_auto_sync(interval_seconds=1800)
    start_survey_key_poller(interval_seconds=20)
    start_code_hot_reloader(interval_seconds=10)
    start_weekly_briefing_scheduler(to_email="cx@bebesup.co.kr", target_weekday=2, target_hour=16, target_minute=0)
    import time
    while True:
        try:
            with ThreadedTCPServer(("0.0.0.0", PORT), CustomHandler) as httpd:
                server_ref["httpd"] = httpd
                cur_ip = get_local_ip()
                print("==================================================")
                print("[START] 베베숲 VOC 대시보드 항시 가동 서버 시작!")
                print(f" - 로컬 PC 접속:     http://localhost:{PORT}")
                print(f" - 사내 와이파이:    http://{cur_ip}:{PORT}")
                print(f" - 외부/재택/모바일:  Cloudflare 보안 터널 주소 연결 중...")
                print("==================================================")
                httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped by user.")
            if tunnel_info.get("proc"):
                tunnel_info["proc"].terminate()
            break
        except Exception as e:
            sys.stderr.write(f"[{datetime.now()}] Server exception: {e}. Retrying in 2s...\n")
            time.sleep(2)
