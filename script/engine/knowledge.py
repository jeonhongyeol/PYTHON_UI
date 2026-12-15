"""Local retrieval. Only the existing symbol index and confirmed snippets are searched."""

import hashlib
import re
import sqlite3
from contextlib import closing

from app.safety import contains_secret

GROUPS = (
    "엑셀 excel to_excel read_excel openpyxl",
    "중복 drop_duplicates duplicated",
    "가격 price amount",
    "재시도 retry backoff",
    "타임아웃 timeout",
    "페이지 page cursor offset",
    "병합 merge concat join",
    "입수 수집 요청 requests fetch collect",
    "셀리늄 selenium das_common",
    "파싱 parse beautifulsoup",
    "저장 save write export",
    "상품번호 product id",
)


def tokens(text):
    text = text.lower()
    words = set()
    for match in re.finditer(r"[a-z]{2,}|[가-힣]{2,}", text):
        if match.end() - match.start() <= 64:
            words.add(match.group())
        if len(words) >= 40:
            break
    for group in GROUPS:
        if any(k in text for k in group.split()):
            words.update(group.split())
    return sorted(words)[:40]


def check(text):
    if contains_secret(text) or re.search(
        r"(?i)sessionid|private key|(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+|://[^/\s]+@", text
    ):
        raise ValueError("인증·개인정보로 보이는 문자열을 제거한 뒤 다시 시도하세요.")


class Knowledge:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS confirmed(key TEXT PRIMARY KEY,task TEXT,code TEXT)"
            )
            try:
                db.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS snippets USING fts5(origin,terms, tokenize='unicode61')"
                )
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
                db.execute(
                    "CREATE TABLE IF NOT EXISTS plain_snippets(origin TEXT,terms TEXT)"
                )
            self.table = "snippets" if self.fts else "plain_snippets"

    def feedback(self, task, code, remove=False):
        if not task.strip() or not code.strip() or len(task) > 500 or len(code) > 8000:
            raise ValueError("작업명 1~500자와 검토한 코드 1~8000자를 지정하세요.")
        key = hashlib.sha256(code.strip().encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM confirmed WHERE key=?", (key,))
            db.execute(f"DELETE FROM {self.table} WHERE origin=?", (key,))
            if not remove:
                check(task + " " + code)
                compile(code, "case.py", "exec")
                db.execute("INSERT INTO confirmed VALUES(?,?,?)", (key, task, code))
                db.execute(
                    f"INSERT INTO {self.table} VALUES(?,?)", (key, task + " " + code)
                )
        return {"registered": not remove}

    def lookup(self, query, catalogue):
        words = tokens(query)
        if not words:
            return []
        with closing(sqlite3.connect(self.path)) as db:
            if self.fts:
                expr = " OR ".join('"' + w + '"' for w in words)
                rows = db.execute(
                    "SELECT task,code FROM snippets JOIN confirmed ON origin=key WHERE snippets MATCH ? ORDER BY rank LIMIT 2",
                    (expr,),
                )
            else:
                clauses = " OR ".join("terms LIKE ?" for _ in words)
                rows = db.execute(
                    "SELECT task,code FROM plain_snippets JOIN confirmed ON origin=key WHERE "
                    + clauses
                    + " LIMIT 2",
                    ["%" + w + "%" for w in words],
                )
            hits = [
                {"origin": "성공 · " + task, "excerpt": code[:600]}
                for task, code in rows
            ]
        if catalogue and len(hits) < 2:
            with closing(sqlite3.connect(catalogue.db)) as db:
                # Only index names and calls, never save a second copy of user files.
                terms = " OR ".join("lower(c.name) LIKE ?" for _ in words)
                rows = db.execute(
                    f"""SELECT f.path,f.name,f.line,f.end,count(distinct c.name) score
                    FROM symbols c JOIN symbols f ON f.path=c.path AND c.line BETWEEN f.line AND f.end
                    WHERE f.kind='함수' AND ({terms})
                    GROUP BY f.path,f.line ORDER BY score DESC,f.path LIMIT 6""",
                    ["%" + w + "%" for w in words],
                )
                for path, name, start, end, _ in rows:
                    try:
                        code = catalogue.source(catalogue.python_file(path))
                        excerpt = "\n".join(code.splitlines()[start - 1 : end])
                        check(path + excerpt)
                    except (ValueError, OSError):
                        continue
                    hits.append(
                        {"origin": f"{path}:{start} {name}", "excerpt": excerpt[:600]}
                    )
                    if len(hits) == 2:
                        break
        return hits
