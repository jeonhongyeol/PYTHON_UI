"""Project-local SQLite conversation retrieval. No model training or code execution."""

import hashlib
import json
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime

FOLLOW = re.compile(
    r"이어서|이전|아까|방금|앞에서|지난|그거|그걸|위 코드|다시|추가해|고쳐줘|수정해|계속"
)
ERROR = re.compile(
    r"(?m)^[ \t]*(?:[\w.]+\.)?(\w*(?:Error|Exception|Warning)):[ \t]*([^\n]*)"
)
STATES = ("미확인", "성공", "실패")
HEADER = b"<!-- pynote "


# Recording is local. A variable name alone is not a credential.
# This heuristic is not a guarantee of detecting every possible secret.
JOURNAL_PRIVATE = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+|"
    r"://[^/\s]+@|"
    r"\bbearer[ \t]+[A-Za-z0-9_.~+/-]{3,}|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"
)
JOURNAL_ASSIGNMENT = re.compile(
    r"""(?ix)
    (?<![\w.-])(?:authorization|cookies?|session[_-]?id|access[_-]?token|
    refresh[_-]?token|token|secret|password|passwd|api[_-]?key|service[_-]?key|
    client[_-]?secret|비밀번호|인증키)["']?\s*[:=]\s*(?!=)
    (?:
        ["'][^"'\r\n]+["'] |
        [^\s"'{}()[\],;:]+(?=[ \t]*(?:$|[\r\n,;}\]]))
    )
    """,
    re.MULTILINE,
)


def safe(value):
    return not (JOURNAL_PRIVATE.search(value) or JOURNAL_ASSIGNMENT.search(value))


def classify(focus, agency="", folder=""):
    path = focus.replace("\\", "/").strip("/")
    directory = folder.strip().replace("\\", "/").strip("/") or path.rpartition("/")[0]
    return agency.strip() or directory.partition("/")[0] or "미분류", directory


def diagnosis(text):
    lines = []
    for m in ERROR.finditer(text):
        detail = m[2][:300]
        if not safe(detail) or re.search(r"[/\\]|https?:|@", detail):
            detail = "상세 제외"
        lines.append(m[1] + ": " + detail)
    return "\n".join(lines)


class Journal:
    def __init__(self, state, key):
        self.folder = state / f"project-{key}" / "log"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "history.sqlite3"
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS chats(
            id TEXT UNIQUE NOT NULL, stamp TEXT NOT NULL, focus TEXT NOT NULL,
            agency TEXT NOT NULL, folder TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL,
            code TEXT NOT NULL, files TEXT NOT NULL, error TEXT NOT NULL, status TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '', parent TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS by_scope ON chats(agency,folder,stamp DESC);
            CREATE INDEX IF NOT EXISTS by_folder ON chats(folder,stamp DESC);
            CREATE INDEX IF NOT EXISTS by_result ON chats(agency,folder,status,stamp DESC);
            CREATE INDEX IF NOT EXISTS by_file ON chats(focus,stamp DESC);
            CREATE INDEX IF NOT EXISTS by_date ON chats(stamp DESC);
            CREATE TABLE IF NOT EXISTS outcomes(chat TEXT,stamp TEXT,status TEXT,note TEXT);
            CREATE INDEX IF NOT EXISTS by_chat ON outcomes(chat);
            CREATE TABLE IF NOT EXISTS imported(path TEXT PRIMARY KEY, version TEXT);
            """)
            try:
                db.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(body,tokenize='trigram')"
                )
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            if self.fts and not db.execute("SELECT 1 FROM lookup LIMIT 1").fetchone():
                for row in db.execute("SELECT rowid FROM chats"):
                    self.index(db, row["rowid"])
            self.migrate(db)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def index(self, db, rid):
        if self.fts:
            db.execute("DELETE FROM lookup WHERE rowid=?", (rid,))
            db.execute(
                """INSERT INTO lookup(rowid,body)
            SELECT rowid,question||char(10)||answer||char(10)||code||char(10)||files||char(10)||
            error||char(10)||note||char(10)||focus||char(10)||agency||char(10)||folder||
            char(10)||coalesce((SELECT group_concat(note,char(10)) FROM outcomes WHERE chat=chats.id),'')
            FROM chats WHERE rowid=?""",
                (rid,),
            )

    def insert(
        self,
        db,
        ident,
        stamp,
        focus,
        agency,
        folder,
        question,
        answer,
        code,
        files,
        error,
        status,
        parent="",
    ):
        if not all(
            safe(v)
            for v in (question, answer, code, files, focus, agency, folder, error)
        ):
            return ""
        cursor = db.execute(
            """INSERT OR IGNORE INTO chats
            (id,stamp,focus,agency,folder,question,answer,code,files,error,status,parent)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                ident,
                stamp,
                focus,
                agency,
                folder,
                question,
                answer,
                code,
                files,
                error,
                status,
                parent,
            ),
        )
        if cursor.rowcount:
            self.index(db, cursor.lastrowid)
        return ident

    def migrate(self, db):
        for path in self.folder.glob("????-??-??.md"):
            if path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            version = f"{stat.st_size}/{stat.st_mtime_ns}"
            if db.execute(
                "SELECT 1 FROM imported WHERE path=? AND version=?",
                (path.name, version),
            ).fetchone():
                continue
            with path.open("rb") as f:
                while line := f.readline(8192):
                    if not line.startswith(HEADER) or not line.endswith(b" -->\n"):
                        continue
                    try:
                        m = json.loads(line[len(HEADER) : -5])
                        size = int(m["size"])
                        if not 0 < size <= stat.st_size - f.tell():
                            continue
                        ident = hashlib.sha256(
                            f"{path.name}/{f.tell()}/{m['sha']}".encode()
                        ).hexdigest()
                        raw = f.read(size)
                        if hashlib.sha256(raw).hexdigest() != m["sha"]:
                            continue

                        def unbox(data):
                            lines = data.decode().split("\n", 3)
                            return lines[3].rsplit("\n", 3)[0]

                        question = unbox(raw[: m["answer"]].split(b"### ", 1)[1])
                        answer = unbox(raw[m["answer"] : m["end"]])
                        code = raw[m["offset"] : m["offset"] + m["code"]].decode()
                        extra = (
                            raw[m["end"] :]
                            .partition("### 생성 파일".encode())[2]
                            .decode()
                        )
                        self.insert(
                            db,
                            ident,
                            path.stem + " " + m["time"],
                            m["focus"],
                            *classify(m["focus"]),
                            question,
                            answer,
                            code,
                            extra,
                            "",
                            STATES[0],
                        )
                    except (ValueError, KeyError, IndexError, TypeError, OverflowError):
                        continue
            db.execute(
                "INSERT OR REPLACE INTO imported VALUES(?,?)", (path.name, version)
            )

    def save(self, body, result, failed=False):
        if body.get("_skip_journal"):
            return ""
        q = str(body.get("question") or "")
        error = diagnosis(str(body.get("console") or q))
        if not body.get("console") and (
            "Traceback (most recent call last)" in q or error
        ):
            q = (
                "[오류 로그 생략] "
                + " ".join(
                    line
                    for line in q.splitlines()
                    if FOLLOW.search(line) and not ERROR.search(line)
                )[:500]
            )
        focus = str(body.get("focus") or result.get("target") or "")
        agency, folder = classify(
            focus, str(body.get("agency") or ""), str(body.get("folder") or "")
        )
        code = (
            result.get("proposal") or result.get("example") or result.get("code") or ""
        )
        answer = result.get("text") or result.get("model") or "수정안"
        files = json.dumps(result.get("files") or {}, ensure_ascii=False)
        parent = (body.get("_past") or {}).get("id", "")
        with self.db() as db:
            return self.insert(
                db,
                uuid.uuid4().hex,
                datetime.now().isoformat(" ", timespec="seconds"),
                focus,
                agency,
                folder,
                q,
                answer,
                code,
                files,
                error,
                "실패" if failed else "미확인",
                parent,
            )

    def update(self, body):
        status = body.get("status")
        note = str(body.get("note") or "").strip()
        agency = str(body.get("agency") or "").strip() or "미분류"
        folder = str(body.get("folder") or "").strip().replace("\\", "/").strip("/")
        if status not in STATES or not all(safe(x) for x in (note, agency, folder)):
            raise ValueError("상태나 민감정보를 확인하세요.")
        with self.db() as db:
            row = db.execute(
                "SELECT rowid,id FROM chats WHERE id=?", (body.get("id"),)
            ).fetchone()
            if not row:
                raise ValueError("기록을 찾을 수 없습니다.")
            db.execute(
                "UPDATE chats SET agency=?,folder=?,status=?,note=? WHERE id=?",
                (agency, folder, status, note, row["id"]),
            )
            db.execute(
                "INSERT INTO outcomes VALUES(?,?,?,?)",
                (
                    row["id"],
                    datetime.now().isoformat(" ", timespec="seconds"),
                    status,
                    note,
                ),
            )
            self.index(db, row["rowid"])
        return {"status": status}

    def categories(self):
        with self.db() as db:
            return {
                key: [
                    r[0]
                    for r in db.execute(
                        "SELECT DISTINCT "
                        + key
                        + " FROM chats WHERE "
                        + key
                        + "!='' ORDER BY 1 LIMIT 500"
                    )
                ]
                for key in ("agency", "folder")
            }

    def confirmed_note(self, focus, text):
        error = diagnosis(text)
        if not focus or not error or len(error)>300 or "상세 제외" in error:
            return ""
        # Normalize only changing source positions. Keep keys, status codes and values.
        def signature(message):
            return re.sub(r"(?i)\b(line|row|column|char) [0-9]+\b", r"\1 #", message)

        with self.db() as db:
            row = db.execute(
                "SELECT status, note FROM chats WHERE focus=? AND error=? AND status IN ('성공','실패') "
                "ORDER BY stamp DESC,rowid DESC LIMIT 1", (focus,error)
            ).fetchone()
            if not row and signature(error) != error:
                recent = db.execute(
                    "SELECT status,note,error FROM chats WHERE focus=? AND status IN ('성공','실패') "
                    "AND error!='' ORDER BY stamp DESC,rowid DESC LIMIT 32", (focus,)
                )
                row = next((r for r in recent if signature(r["error"]) == signature(error)), None)
        if row and row["status"]=="성공" and safe(row["note"]):
            return row["note"].strip()[:160]
        return ""

    def recall(self, body):
        query = diagnosis(str(body.get("console") or "")) or str(
            body.get("question") or ""
        )
        scope = {
            "focus": str(body.get("focus") or ""),
            "agency": str(body.get("agency") or ""),
            "folder": str(body.get("folder") or ""),
            "auto": True,
        }
        selected = str(body.get("journal_id") or "")
        hits = self.search(query, selected=selected, **scope)
        if not selected and not FOLLOW.search(query):
            avoid = self.search(query, status="실패", **scope)
            if avoid and hits:
                hits[0]["warning"] = avoid[0]["excerpt"][:160]
            elif avoid:
                return avoid
        return hits

    def detail(self, ident):
        with self.db() as db:
            row = db.execute("SELECT * FROM chats WHERE id=?", (ident,)).fetchone()
            if not row:
                raise ValueError("기록을 찾을 수 없습니다.")
            return {
                **dict(row),
                "outcomes": [
                    dict(r)
                    for r in db.execute(
                        "SELECT stamp,status,note FROM outcomes WHERE chat=? ORDER BY rowid",
                        (ident,),
                    )
                ],
            }

    def search(
        self,
        query="",
        focus="",
        selected="",
        auto=False,
        agency="",
        folder="",
        status="",
        offset=0,
    ):
        query = query.strip()[:512]
        follow = auto and not status and bool(FOLLOW.search(query))
        if auto and not selected:
            agency, folder = classify(focus, agency, folder)
        where = []
        args = []
        for key, value in (
            ("id", selected),
            ("agency", agency),
            ("folder", folder),
            ("status", status),
        ):
            if (not selected or key == "id") and (value or (key == "folder" and auto)):
                where.append("c." + key + "=?")
                args.append(value)
        if auto and not selected:
            if status == "실패":
                where.append("(c.note!='' OR c.error!='')")
            elif follow:
                where.append("c.status!='실패'")
                where.append("c.focus=?")
                args.append(focus)
            else:
                where.append("c.status='성공'")
        if not selected and not follow and re.fullmatch(r"\d{4}-\d{2}-\d{2}", query):
            where.append("c.stamp BETWEEN ? AND ?")
            args.extend([query, query + " 23:59:59"])
            query = ""
        terms = (
            list(dict.fromkeys(re.findall(r"[\w]+", query.lower())))[:10]
            if not selected and not follow
            else []
        )
        if auto and not selected and not follow:
            terms = [
                w
                for w in terms
                if len(w) >= 2
                and w
                not in {
                    "코드",
                    "수정",
                    "작성",
                    "해줘",
                    "파이썬",
                    "추가",
                    "수정해줘",
                    "함수",
                    "작성해줘",
                }
            ]
            if not terms:
                return []
        joins = ""
        order = "c.stamp DESC,c.rowid DESC"
        indexed = [term for term in terms if self.fts and len(term) >= 3]
        if indexed:
            joins = " JOIN lookup ON lookup.rowid=c.rowid"
            where.append("lookup MATCH ?")
            args.append(
                (" OR " if auto else " AND ").join('"' + term + '"' for term in indexed)
            )
            order = "bm25(lookup)," + order
        for word in terms:
            if word in indexed or (auto and indexed):
                continue
            fields = (
                "question",
                "answer",
                "error",
                "note",
                "focus",
                "agency",
                "folder",
                "code",
                "files",
            )
            where.append(
                "("
                + " OR ".join("instr(lower(c." + field + "),?)>0" for field in fields)
                + " OR EXISTS(SELECT 1 FROM outcomes o WHERE o.chat=c.id AND instr(lower(o.note),?)>0))"
            )
            args.extend([word] * (len(fields) + 1))
        sql = (
            """SELECT c.id,c.stamp AS date,c.agency,c.folder,c.focus,c.status,
        substr(c.question,1,240) AS q,substr(c.answer,1,380) AS a,substr(c.error,1,240) AS e,
        substr(c.note,1,240) AS n FROM chats c"""
            + joins
        )
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY " + order + " LIMIT ? OFFSET ?"
        args.extend([1 if auto or selected else 12, max(0, int(offset))])
        with self.db() as db:
            hits = []
            for row in db.execute(sql, args):
                item = dict(row)
                item["excerpt"] = (
                    f"[{row['status']}] {row['n']}\n{row['e']}\n질문 {row['q']}\n답변 {row['a']}"
                )
                if auto and row["status"] == "성공" and not selected:
                    example = db.execute(
                        "SELECT substr(code,1,170) FROM chats WHERE id=?", (row["id"],)
                    ).fetchone()[0]
                    item["excerpt"] = (
                        f"성공 메모 {row['n'][:120]}\n{row['e'][:80]}\n질문 {row['q'][:100]}\n답변 {row['a'][:120]}\n참고 코드 발췌 {example}"
                    )
                if auto and row["status"] == "실패":
                    item["excerpt"] = (
                        f"피할 사례 {row['n'][:180]} {row['e'][:120]} {row['q'][:100]}"
                    )
                item["score"] = len(terms)
                if selected or (follow and not focus):
                    code = db.execute(
                        "SELECT code FROM chats WHERE id=? AND length(cast(code AS blob))<=2000000",
                        (row["id"],),
                    ).fetchone()
                    if code and code[0] and row["status"] != "실패":
                        item["code"] = code[0]
                hits.append(item)
            return hits
