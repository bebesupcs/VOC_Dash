"""
구글 드라이브 클레임 사진 자동 동기화 모듈 (전 연도 자동 분기 지원: 2026, 2027, ...)
- Google Drive 폴더: https://drive.google.com/drive/folders/1KwBoSMdPf7OEeesMG92bN_WrazLf1UUM
- 로컬/NAS 대상 루트: X:/9. 클레임 사진/<YYYY> (또는 /app/claim_photos/<YYYY>)
"""

import os
import sys
import re
from datetime import datetime
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

GDRIVE_FOLDER_ID = "1KwBoSMdPf7OEeesMG92bN_WrazLf1UUM"
GDRIVE_URL = f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def get_photos_root_dir():
    """연도별 하위 폴더(2026, 2027, ...)를 포함하는 클레임 사진 마스터 루트 디렉토리 반환"""
    candidates = [
        Path("/photos"),
        Path("/app/claim_photos"),
        Path("/data/9. 클레임 사진"),
        Path(r"X:\9. 클레임 사진"),
        Path(r"X:\11. VOC, CCM 자료 등\9. 클레임 사진"),
        BASE_DIR / "claim_photos",
    ]
    for c in candidates:
        if c.exists():
            return c
    fallback = BASE_DIR / "claim_photos"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def get_target_photos_dir(year=None):
    yr = str(year or datetime.now().year)
    target = get_photos_root_dir() / yr
    target.mkdir(parents=True, exist_ok=True)
    return target


def normalize_synced_photo_folders(target_dir):
    """
    구글 드라이브에서 다운로드된 '2026년' 등의 중복 하위 폴더나
    날짜 범위 없는 중복 주차 폴더('11월 5주차' 등)를
    표준 운영주차 폴더('11월 5주(1126~1202)')로 단일 통합합니다.
    """
    import shutil
    target_path = Path(target_dir)
    if not target_path.exists():
        return

    img_exts = (".jpg", ".jpeg", ".png", ".webp")

    def ensure_readable(p: Path):
        if os.name != "nt":
            try:
                os.chmod(str(p), 0o777 if p.is_dir() else 0o666)
            except Exception:
                pass

    # 1. 2026년 등 중복 연도 폴더 내 주차 폴더 상위로 이동/복사
    for sub in list(target_path.iterdir()):
        if sub.is_dir() and re.match(r"^202\d(년)?$", sub.name):
            for week_dir in sub.iterdir():
                if week_dir.is_dir():
                    dest = target_path / week_dir.name
                    dest.mkdir(parents=True, exist_ok=True)
                    ensure_readable(dest)
                    for img in week_dir.iterdir():
                        if img.is_file() and img.suffix.lower() in img_exts:
                            out_f = dest / img.name
                            if not out_f.exists():
                                shutil.copy2(str(img), str(out_f))
                            ensure_readable(out_f)
            try:
                shutil.rmtree(str(sub), ignore_errors=True)
            except Exception:
                pass

    # 2. 날짜 범위가 포함된 표준 폴더('M월 W주(MMDD~MMDD)') 매핑 구성
    week_dirs = [d for d in target_path.iterdir() if d.is_dir()]
    canonical_by_key = {}
    for d in week_dirs:
        m = re.match(r"^(\d+)월\s*(\d+)주차?\(\d{4}~\d{4}\)$", d.name.strip())
        if m:
            key = f"{int(m.group(1))}월 {int(m.group(2))}주"
            canonical_by_key[key] = d

    # 3. 날짜 범위 없는 중복 폴더('11월 5주차', '11월 5주' 등) -> 표준 폴더로 일원화 통합
    for d in week_dirs:
        if d in canonical_by_key.values():
            continue
        m = re.match(r"^(\d+)월\s*(\d+)주차?$", d.name.strip())
        if not m:
            continue
        key = f"{int(m.group(1))}월 {int(m.group(2))}주"
        canon = canonical_by_key.get(key)
        if not canon or canon == d:
            continue

        all_ok = True
        for img in list(d.iterdir()):
            if img.is_file() and img.suffix.lower() in img_exts:
                target_file = canon / img.name
                try:
                    if not target_file.exists():
                        shutil.copy2(str(img), str(target_file))
                    ensure_readable(target_file)
                except Exception:
                    all_ok = False
        if all_ok:
            try:
                shutil.rmtree(str(d))
            except Exception:
                pass


def sync_claim_photos_from_gdrive(quiet=True):
    """
    구글 드라이브 폴더로부터 클레임 사진을 로컬 디렉토리로 동기화합니다.
    비이미지 문서(구글 닥스, 스프레드시트 등)로 인한 실패 시 개별 파일 단위로 안전하게 다운로드합니다.
    """
    try:
        import gdown
    except ImportError:
        import subprocess
        print("[GDrive Sync] gdown 패키지가 없어 자동 설치를 진행합니다...")
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "--no-cache-dir", "gdown"], check=True)
            import gdown
            print("[GDrive Sync] gdown 자동 설치 성공!")
        except Exception as pie:
            print(f"[GDrive Sync] gdown 자동 설치 실패: {pie}")
            return False, f"gdown 패키지 설치 실패: {pie}"

    import urllib.request

    root_dir = get_photos_root_dir()
    current_year = str(datetime.now().year)

    def normalize_all_year_dirs():
        if not root_dir.exists():
            return
        for ydir in list(root_dir.iterdir()):
            if ydir.is_dir() and re.match(r"^202\d$", ydir.name):
                try:
                    normalize_synced_photo_folders(ydir)
                except Exception as ne:
                    print(f"[GDrive Sync] {ydir.name} 폴더 정규화 알림: {ne}")

    def count_local_images():
        cnt = 0
        for root, dirs, files in os.walk(root_dir):
            for f in files:
                if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    cnt += 1
        return cnt

    print(f"[GDrive Sync] 구글 드라이브 폴더({GDRIVE_FOLDER_ID}) ➔ {root_dir} (전 연도 자동 분기) 동기화 시작...")

    # 0차: 기존 연도별 중복 폴더 먼저 정규화/통합 (컨테이너 권한으로 즉시 정리)
    normalize_all_year_dirs()

    # 1차 시도: skip_download=True로 목록만 빠르게 조회 후 연도별 미보유 이미지만 증분 다운로드
    downloaded_new = 0
    try:
        items = gdown.download_folder(url=GDRIVE_URL, skip_download=True, quiet=True)
        for item in items:
            fname = getattr(item, 'name', '') or os.path.basename(getattr(item, 'path', ''))
            fid = getattr(item, 'id', '')
            fpath = getattr(item, 'path', '')
            if fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp")) and fid:
                rel_p = Path(fpath) if fpath else Path(fname)
                # '2026년/11월 5주(1126~1202)/a.jpg' -> year='2026', sub=['11월 5주(1126~1202)', 'a.jpg']
                # '2027년/1월 1주(1231~0106)/b.jpg' -> year='2027', sub=['1월 1주(1231~0106)', 'b.jpg']
                parts = list(rel_p.parts)
                target_year = current_year
                if parts:
                    ym = re.match(r"^(202\d)(년)?$", parts[0])
                    if ym:
                        target_year = ym.group(1)
                        parts = parts[1:]
                year_dir = root_dir / target_year
                out_p = year_dir.joinpath(*parts) if parts else year_dir / fname
                if not out_p.exists():
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    if os.name != "nt":
                        try:
                            os.chmod(str(year_dir), 0o777)
                            os.chmod(str(out_p.parent), 0o777)
                        except Exception:
                            pass
                    try:
                        direct_url = f"https://drive.google.com/uc?id={fid}"
                        req = urllib.request.Request(direct_url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(req, timeout=20) as resp:
                            content = resp.read()
                            if len(content) > 1000:
                                with open(str(out_p), "wb") as fp:
                                    fp.write(content)
                                if os.name != "nt":
                                    try:
                                        os.chmod(str(out_p), 0o666)
                                    except Exception:
                                        pass
                                downloaded_new += 1
                    except Exception:
                        pass
    except Exception as list_e:
        print(f"[GDrive Sync] 증분 목록 조회 실패({list_e}), gdown 일괄 모드로 전환합니다.")
        try:
            gdown.download_folder(
                url=GDRIVE_URL,
                output=str(get_target_photos_dir(current_year)),
                quiet=quiet,
                use_cookies=False
            )
        except Exception as e:
            print(f"[GDrive Sync] 일괄 다운로드 알림: {str(e)[:80]}...")

    # 전 연도 폴더 평탄화 및 대시보드 호환 정규화
    normalize_all_year_dirs()

    total_imgs = count_local_images()
    print(f"[GDrive Sync] [OK] 총 {total_imgs}개 클레임 사진 동기화 완료 (신규 {downloaded_new}건).")
    return True, f"동기화 성공 (총 {total_imgs}개 사진 보유, 신규 {downloaded_new}건)"


if __name__ == "__main__":
    success, msg = sync_claim_photos_from_gdrive(quiet=False)
    sys.exit(0 if success else 1)

