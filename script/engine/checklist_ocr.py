"""Optional local OCR for CHECKLIST screenshots; no network or model residency."""
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path
from contextlib import closing

class ChecklistOCR:
    def __init__(self, state):
        self.db = Path(state) / "checklist-ocr.sqlite3"

    def clear(self):
        if self.db.is_file():
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute('DELETE FROM images')

    def executable(self):
        found = shutil.which("tesseract")
        if found:
            return found
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        return str(candidate) if candidate.is_file() else None

    def text(self, path):
        try:
            import psutil
        except ImportError:
            return "", "psutil 미설치 · OCR 보류"
        if psutil.virtual_memory().available < 768 * 1024**2:
            return "", "RAM 여유 부족 · OCR 보류"
        stat = path.stat()
        if stat.st_size > 10 * 1024**2:
            return "", "이미지 크기 제한"
        binary = self.executable()
        if not binary:
            return "", "Tesseract 미설치 (이미지 원본만 조회 가능)"
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("CREATE TABLE IF NOT EXISTS images(path TEXT PRIMARY KEY, stamp TEXT, text TEXT)")
            stamp = f"{stat.st_size}:{stat.st_mtime_ns}:kor+eng:v2"
            row = con.execute("SELECT text FROM images WHERE path=? AND stamp=?", (str(path), stamp)).fetchone()
            if row:
                return row[0], "OCR 캐시"
        try:
            from PIL import Image
            with Image.open(path) as image:
                if image.width * image.height > 12_000_000:
                    return "", "이미지 해상도 제한"
            env = dict(os.environ, OMP_THREAD_LIMIT="1")
            run = subprocess.run([binary, str(path), "stdout", "-l", "kor+eng", "--psm", "11"],
                                 capture_output=True, timeout=25, env=env,
                                 creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            # Tesseract can return success after loading only one requested language.
            diagnostic = run.stderr.lower()
            if run.returncode or b"failed loading language" in diagnostic or b"error opening data file" in diagnostic:
                return "", "OCR 실패: 한국어/영어 언어 데이터 확인"
            text = run.stdout.decode("utf-8", errors="replace")[:30000]
            after = path.stat()
            if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
                return "", "이미지가 변경되어 재학습 필요"
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute("INSERT OR REPLACE INTO images VALUES(?,?,?)", (str(path), stamp, text))
            return text, "OCR 완료"
        except (ImportError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return "", "OCR 미완료: " + type(exc).__name__

    def cached(self, path):
        if not self.db.is_file():
            return ""
        stat = path.stat()
        stamp = f"{stat.st_size}:{stat.st_mtime_ns}:kor+eng:v2"
        with closing(sqlite3.connect(self.db)) as con, con:
            row = con.execute("SELECT text FROM images WHERE path=? AND stamp=?", (str(path), stamp)).fetchone()
        return row[0] if row else ""
