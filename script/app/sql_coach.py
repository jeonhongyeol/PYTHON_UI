"""Basic SQL drafts with explicit filters for changes. Does not run them."""
import re

IDENT = r"[A-Za-z가-힣_][A-Za-z0-9가-힣_]*"
LIT = r"'(?:[^']|'')*'|-?\d+(?:\.\d+)?"
KEYWORDS = {
    "select", "from", "where", "delete", "and", "or", "not", "null", "like", "in",
    "between", "is", "order", "by", "limit", "asc", "desc", "insert", "update",
    "drop", "join", "group", "having", "union", "table", "into", "values", "set",
    "create", "alter", "index", "on", "as", "distinct", "all", "any", "exists",
    "case", "when", "then", "else", "end", "true", "false", "escape",
}
COMPLEX = re.compile(
    r"join|조인|서브쿼리|subquery|\bupdate\b|\binsert\b|\bdrop\b|\balter\b|\btruncate\b|"
    r"\bunion\b|group\s+by|having|집계|윈도우|\bover\s*\(|\bwith\b|cte|프로시저|트리거|"
    r"\bgrant\b|\brevoke\b|\bmerge\b|upsert",
    re.I,
)
CMP = {"이상": ">=", "이하": "<=", "초과": ">", "미만": "<"}
GRAMMAR = """조회·삭제 SQL

조회
SELECT 열1, 열2
FROM 테이블
WHERE 열 = '값'
ORDER BY 열 DESC
LIMIT 20;

삭제
DELETE FROM 테이블
WHERE 열 = '값';

조건
- 같다: 열 = '값'  또는  열 = 1
- 다르다: 열 <> '값'
- 크다·작다: 열 > 10, 열 <= 10
- 포함: 열 LIKE '%단어%'
- 시작: 열 LIKE '단어%'
- 여러 값: 열 IN (1, 2, 3)
- 범위: 열 BETWEEN 1 AND 10
- 빈 값: 열 IS NULL
- 그리고·또는: AND, OR

WHERE 없는 DELETE는 만들지 않습니다.
예시 · sales에서 region별 amount 합계 / users와 orders를 id 기준 조인 / users에 id, name 추가 / users에서 id가 3인 name을 서울로 변경. DROP은 지원하지 않습니다.

예: users에서 name이 홍길동인 행 조회
예: orders에서 id가 3인 행 삭제"""


def wants(question):
    text = str(question or "")
    if re.search(r"sql|쿼리|\bselect\b|\bdelete\b|\bwhere\b|\bupdate\b|\binsert\b|\bdrop\b|\balter\b", text, re.I):
        return True
    if re.search(r"조인|\bjoin\b", text, re.I) and re.search(r"조회|삭제|쿼리|sql|테이블|select|from", text, re.I):
        return True
    if re.search(r"(테이블).{0,40}(조회|삭제|지워)", text) or re.search(r"(조회|삭제|지워).{0,12}(쿼리)", text):
        return True
    return bool(re.search(rf"{IDENT}\s*에서\s*{IDENT}\s*(?:이|가|은|는).+(조회|삭제|지워)", text))


def _ident(name):
    if not isinstance(name, str) or name.casefold() in KEYWORDS or not re.fullmatch(IDENT, name) or len(name) > 40:
        raise ValueError("테이블·열 이름은 문자로 시작하는 40자 이하여야 합니다.")
    if name.isascii():
        return name
    return '"' + name.replace('"', '""') + '"'


def _literal(raw, *, clean_ending=True):
    text = str(raw).strip().strip("\"'“”‘’")
    if clean_ending:
        text = re.sub(r"(?:인|인행|행|것|데이터)$", "", text).strip()
    if not text or any(ch in text for ch in ";\n\r"):
        raise ValueError("비교할 값을 적어 주세요. 예: name이 홍길동")
    if re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", text):
        return text
    if text.casefold() == "null":
        return "NULL"
    return "'" + text.replace("'", "''") + "'"


def _like(raw, mode):
    text = str(raw).strip().strip("\"'“”‘’")
    if not text:
        raise ValueError("LIKE에 넣을 글자를 적어 주세요.")
    escaped = text.replace("\\", "\\\\").replace("'", "''").replace("%", "\\%").replace("_", "\\_")
    body = escaped + "%" if mode == "prefix" else "%" + escaped + "%"
    return f"'{body}' ESCAPE '\\'"


def _clause_sql(col, body):
    col = _ident(col)
    body = body.strip()
    match = re.fullmatch(rf"(.+?)\s*(?:와|과)\s*(.+?)\s*사이", body)
    if match:
        return f"{col} BETWEEN {_literal(match[1])} AND {_literal(match[2])}"
    if re.fullmatch(r"(?:비어\s*있(?:는|음)?|null|널|없음|빈\s*값)", body, re.I):
        return f"{col} IS NULL"
    if "," in body and not re.fullmatch(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?", body.strip()):
        items = [_literal(part) for part in body.split(",")]
        if not 1 < len(items) <= 20:
            raise ValueError("IN 조건은 값 2~20개입니다.")
        return f"{col} IN ({', '.join(items)})"
    match = re.fullmatch(r"(.+?)\s*(이상|이하|초과|미만)", body)
    if match:
        return f"{col} {CMP[match[2]]} {_literal(match[1])}"
    match = re.fullmatch(r"(.+?)\s*(?:로|으로)\s*시작(?:하는|한)?", body)
    if match:
        return f"{col} LIKE {_like(match[1], 'prefix')}"
    match = re.fullmatch(r"(.+?)\s*(?:을|를)?\s*포함(?:하는|한)?", body)
    if match:
        return f"{col} LIKE {_like(match[1], 'contains')}"
    match = re.fullmatch(r"(.+?)\s*(?:이|가)?\s*아닌", body)
    if match:
        return f"{col} <> {_literal(match[1])}"
    match = re.fullmatch(rf"(=|<>|!=|>=|<=|>|<|like)\s*(.+)", body, re.I)
    if match:
        op = "LIKE" if match[1].casefold() == "like" else match[1]
        return f"{col} {op} {_literal(match[2])}"
    return f"{col} = {_literal(body)}"


def _split_conditions(text):
    """Split AND/OR words that are outside quotes. BETWEEN keeps its own AND."""
    tokens = ("이거나", "그리고", "또는", "이고", "and", "or")
    parts, joiners, buf, quote, index = [], [], [], None, 0
    while index < len(text):
        char = text[index]
        if quote:
            buf.append(char)
            if char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"":
            quote = char
            buf.append(char)
            index += 1
            continue
        found = next((token for token in tokens if text[index:index + len(token)].casefold() == token), None)
        if found:
            before = text[index - 1] if index else ""
            after = text[index + len(found):index + len(found) + 1]
            if found.isascii() and ((before.isalnum() or before == "_") or (after.isalnum() or after == "_")):
                found = None
        if found:
            parts.append("".join(buf))
            joiners.append(found)
            buf = []
            index += len(found)
            continue
        buf.append(char)
        index += 1
    parts.append("".join(buf))
    return parts, joiners


def _korean_where(text):
    parts, joiners = _split_conditions(text)
    clauses = []
    for part in parts:
        part = re.sub(r"^(?:그리고|또는)\s*", "", part).strip(" ,.")
        part = re.sub(r"(?:인\s*행|인\s*것|인|행|조회\s*해\s*줘|삭제\s*해\s*줘|해\s*줘|해주세요|주세요)$", "", part).strip()
        if not part or re.fullmatch(r"(조회|삭제|지워|쿼리|sql|전체|모든|전부|데이터)+", part, re.I):
            continue
        match = re.fullmatch(rf"({IDENT})\s*(?:이|가|은|는|=)\s*(.+)", part, re.I)
        if not match:
            raise ValueError("조건은 '열이 값' 형식으로 적어 주세요. 예: name이 홍길동이고 age가 20 이상")
        clauses.append(_clause_sql(match[1], match[2]))
    if len(clauses) - 1 != len([j for j in joiners]):
        joiners = joiners[:len(clauses) - 1]
    sql = []
    for index, clause in enumerate(clauses):
        if index:
            word = "OR" if joiners[index - 1].casefold() in ("또는", "or", "이거나") else "AND"
            sql.append(word)
        sql.append(clause)
    return " ".join(sql)


def _validate_where(where):
    if not where:
        return ""
    if re.search(r"--|/\*|\*/|;", where):
        raise ValueError("조건에는 주석이나 다른 문장을 넣지 않습니다.")
    ident = rf"(?:{IDENT}|\"(?:[^\"]|\"\")*\")"
    clause = re.compile(
        rf"({ident})\s+"
        rf"(?:IS\s+(?:NOT\s+)?NULL|"
        rf"BETWEEN\s+(?:{LIT})\s+AND\s+(?:{LIT})|"
        rf"IN\s*\(\s*(?:{LIT})(?:\s*,\s*(?:{LIT}))*\s*\)|"
        rf"(?:=|<>|!=|>=|<=|>|<|LIKE)\s*(?:{LIT})(?:\s+ESCAPE\s+'\\')?)",
        re.I,
    )
    checked, pos, expect_clause = [], 0, True
    while pos < len(where):
        if where[pos].isspace():
            pos += 1
            continue
        if not expect_clause:
            joiner = re.match(r"(AND|OR)\b", where[pos:], re.I)
            if not joiner:
                raise ValueError("조건은 AND 또는 OR로 연결하세요.")
            checked.append(joiner.group(1).upper())
            pos += joiner.end()
            expect_clause = True
            continue
        matched = clause.match(where, pos)
        if not matched:
            raise ValueError("조건은 열과 값 비교만 쓸 수 있습니다. 예: name = '홍길동'")
        checked.append(matched.group(0))
        pos = matched.end()
        expect_clause = False
    if expect_clause:
        raise ValueError("조건은 열과 값 비교만 쓸 수 있습니다. 예: name = '홍길동'")
    return " ".join(checked)


def _statement(kind, table, columns, where, order, limit):
    table_sql = _ident(table)
    where_sql = _validate_where(where)
    if kind == "delete":
        if not where_sql:
            raise ValueError("WHERE 없는 DELETE는 만들지 않습니다. 예: orders에서 id가 3인 행 삭제")
        return f"DELETE FROM {table_sql}\nWHERE {where_sql};"
    cols = ", ".join(_ident(col) if col != "*" else "*" for col in columns)
    sql = f"SELECT {cols}\nFROM {table_sql}"
    if where_sql:
        sql += f"\nWHERE {where_sql}"
    if order:
        sql += f"\nORDER BY {_ident(order[0])} {order[1]}"
    if limit:
        sql += f"\nLIMIT {limit}"
    return sql + ";"


def _explain(kind, table, columns, where, order, limit):
    title = "삭제 쿼리" if kind == "delete" else "조회 쿼리"
    lines = [title, f"대상 테이블은 {table}입니다."]
    if kind == "select":
        shown = "모든 열" if columns == ["*"] else ", ".join(columns)
        lines.append(f"SELECT는 {shown}을 가져옵니다.")
    else:
        lines.append("DELETE는 WHERE에 맞는 행만 지웁니다.")
    lines.append("WHERE는 비교 조건입니다." if where else "조건이 없어 모든 행을 조회합니다.")
    if order:
        lines.append("ORDER BY DESC는 큰 값·최신이 앞, ASC는 오름차순입니다." if order[1] == "DESC"
                     else "ORDER BY ASC는 작은 값부터 정렬합니다.")
    if limit:
        lines.append(f"LIMIT {limit}은 앞에서 {limit}행만 가져옵니다.")
    lines.append("쿼리는 실행하지 않습니다. DB 도구에 붙여 넣고 결과를 확인하세요.")
    return "\n".join(lines)


def _read_sql(text):
    match = re.search(r"(select\s+.+?\s+from\s+\S[\s\S]*|delete\s+from\s+\S[\s\S]*)", text, re.I)
    if not match:
        return None
    sql = match.group(1).strip()
    sql = re.sub(r"\s*(?:설명해\s*줘|설명해|알려\s*줘|이\s*쿼리|이건).*$", "", sql).strip().rstrip(";")
    if re.search(r";\s*\S", sql) or re.search(r"--|/\*", sql):
        raise ValueError("쿼리는 하나만 작성합니다. 주석과 이어진 문장은 읽지 않습니다.")
    sql = " ".join(sql.split())
    if re.match(r"delete\s+from\s+\S+$", sql, re.I):
        raise ValueError("WHERE 없는 DELETE는 만들지 않습니다. 예: orders에서 id가 3인 행 삭제")
    delete = re.fullmatch(
        rf"delete\s+from\s+({IDENT})\s+where\s+(.+)",
        sql, re.I | re.S,
    )
    if delete:
        rendered = _statement("delete", delete[1], [], " ".join(delete[2].split()), None, None)
        return rendered, _explain("delete", delete[1], [], delete[2], None, None)
    select = re.fullmatch(
        rf"select\s+(.+?)\s+from\s+({IDENT})"
        rf"(?:\s+where\s+(.+?))?"
        rf"(?:\s+order\s+by\s+({IDENT})\s+(asc|desc))?"
        rf"(?:\s+limit\s+(\d+))?$",
        sql, re.I | re.S,
    )
    if not select:
        raise ValueError("SELECT 열 FROM 테이블 WHERE 조건 ORDER BY 열 ASC|DESC LIMIT 숫자 형식만 읽습니다.")
    columns = [part.strip() for part in select[1].split(",")]
    if any(col != "*" and not re.fullmatch(IDENT, col) for col in columns):
        raise ValueError("SELECT 열은 이름 또는 * 만 쓸 수 있습니다.")
    limit = int(select[6]) if select[6] else None
    if limit is not None and not 1 <= limit <= 500:
        raise ValueError("LIMIT는 1~500입니다.")
    order = (select[4], select[5].upper()) if select[4] else None
    where = " ".join(select[3].split()) if select[3] else ""
    rendered = _statement("select", select[2], columns, where, order, limit)
    return rendered, _explain("select", select[2], columns, where, order, limit)


def _grammar(question):
    if re.search(r"\bwhere\b|조건", question, re.I) and not re.search(r"\bselect\b|\bdelete\b|조회|삭제", question, re.I):
        head = "WHERE 조건"
    elif re.search(r"삭제|\bdelete\b", question, re.I) and not re.search(r"조회|\bselect\b", question, re.I):
        head = "삭제 쿼리 문법"
    else:
        head = "조회·삭제 문법"
    return head + "\n" + GRAMMAR


def _build(question):
    if COMPLEX.search(question):
        raise ValueError("JOIN, 집계, UPDATE, INSERT 기본 형식을 확인하세요. 예시 · sales에서 region별 amount 합계 / users와 orders를 id 기준 조인 / users에 id, name 추가 / users에서 id가 3인 name을 서울로 변경. DROP은 지원하지 않습니다.")
    raw = _read_sql(question)
    if raw and re.search(r"\bfrom\b", question, re.I):
        return raw
    text = question.strip()
    table = re.search(rf"({IDENT})\s*테이블", text) or re.search(rf"테이블\s*[:：]?\s*({IDENT})", text) or re.search(rf"({IDENT})\s*에서", text)
    if not table:
        if re.search(r"문법|사용법|예제|예시|알려|뭐야|무엇|어떻게|작성", text) or re.fullmatch(
                r"[\s\W]*(sql|select|delete|where|조회|삭제|쿼리)+[\s\W]*", text, re.I):
            return None, _grammar(text)
        raise ValueError("테이블 이름을 적어 주세요. 예: users에서 name이 홍길동인 행 조회")
    if re.search(r"조회", text) and re.search(r"삭제|지워", text):
        raise ValueError("조회와 삭제는 한 번에 하나만 적어 주세요.")
    kind = "delete" if re.search(r"삭제|지워|\bdelete\b", text, re.I) else "select"
    body = text
    body = re.sub(rf"{re.escape(table[1])}\s*테이블", " ", body)
    body = re.sub(rf"{re.escape(table[1])}\s*에서", " ", body)
    body = re.sub(r"테이블|에서", " ", body)
    columns = ["*"]
    picked = re.search(rf"((?:{IDENT}\s*,\s*)+{IDENT}|{IDENT})\s*만", body)
    if picked and kind == "select":
        columns = [part.strip() for part in picked[1].split(",")]
        body = body.replace(picked[0], " ")
    limit = None
    limited = re.search(r"(?:상위|최근|limit)\s*(\d+)|\b(\d+)\s*건", body, re.I)
    if limited and kind == "select":
        limit = int(limited[1] or limited[2])
        if not 1 <= limit <= 500:
            raise ValueError("건수는 1~500입니다.")
        body = body.replace(limited[0], " ")
    order = None
    ordered = re.search(rf"({IDENT})\s*(내림차순|오름차순|desc|asc)(?:으로|로)?", body, re.I)
    if ordered and kind == "select":
        order = (ordered[1], "DESC" if ordered[2].casefold() in ("내림차순", "desc") else "ASC")
        body = body.replace(ordered[0], " ")
    body = re.sub(
        r"(?<![A-Za-z0-9가-힣_])(?:조회|삭제|지워|해주세요|해줘|주세요|쿼리|sql|데이터|전체|모든|전부)(?![A-Za-z0-9가-힣_])",
        " ", body, flags=re.I)
    body = re.sub(r"(?<![A-Za-z0-9가-힣_])(?:인\s*)?행(?:을)?(?![A-Za-z0-9가-힣_])", " ", body)
    where = _korean_where(body)
    rendered = _statement(kind, table[1], columns, where, order, limit)
    return rendered, _explain(kind, table[1], columns, where, order, limit)



def _basic(question):
    text = re.sub(r"^(?:SQL|쿼리)\s+", "", question.strip(), flags=re.I)
    text = re.sub(
        r"\s*(?:(?:SQL|쿼리|문)\s*)?(?:작성|만들어|생성|해줘|해주세요|줘|작성해줘|작성해 주세요|만들어줘)[. ]*$",
        "",
        text,
        flags=re.I,
    ).strip()
    group = re.fullmatch(
        rf"({IDENT})\s*(?:테이블)?\s*에서\s*({IDENT})\s*별\s*(?:로\s*)?(?:({IDENT})\s+)?(건수|개수|합계|평균|최대|최소)(?:\s*조회)?",
        text,
    )
    if group:
        table, key = _ident(group[1].removesuffix("테이블")), _ident(group[2])
        func = {
            "건수": "COUNT",
            "개수": "COUNT",
            "합계": "SUM",
            "평균": "AVG",
            "최대": "MAX",
            "최소": "MIN",
        }[group[4]]
        if not group[3] and func != "COUNT":
            raise ValueError("집계할 열을 지정하세요.")
        column = _ident(group[3]) if group[3] else "*"
        return f"SELECT {key}, {func}({column}) AS result_value\nFROM {table}\nGROUP BY {key};"
    join = re.fullmatch(
        rf"({IDENT})\s*(?:와|과)\s*({IDENT})(?:를|을)?\s+({IDENT})\s*(?:기준으로|기준|로|으로)?\s*(?:(LEFT|INNER)\s*)?(?:조인|JOIN)(?:\s*조회)?",
        text,
        re.I,
    )
    if join:
        key = _ident(join[3])
        right = _ident(join[2].removesuffix("를").removesuffix("을"))
        return f"SELECT a.*, b.*\nFROM {_ident(join[1])} AS a\n{(join[4] or 'INNER').upper()} JOIN {right} AS b ON a.{key} = b.{key};"
    insert = re.fullmatch(
        rf"(?:INSERT\s+(?:INTO\s+)?)?({IDENT})\s*(?:테이블)?(?:에)?\s+({IDENT}(?:\s*,\s*{IDENT})*)\s+(?:추가|삽입|INSERT)",
        text,
        re.I,
    )
    if insert:
        cols = [_ident(c.strip()) for c in insert[2].split(",")]
        if len(set(cols)) != len(cols):
            raise ValueError("중복 열을 확인하세요.")
        table = insert[1].removesuffix("에").removesuffix("테이블")
        return f"INSERT INTO {_ident(table)} ({', '.join(cols)})\nVALUES ({', '.join('?' for _ in cols)});"
    update = re.fullmatch(
        rf"({IDENT})\s*(?:테이블)?에서\s+({IDENT})(?:이|가|=)\s*(.+?)인\s+(?:행의\s+)?({IDENT})(?:을|를)\s+(.+?)(?:으로|로)\s*(?:수정|변경)",
        text,
    )
    if update:
        if re.search("그리고|또는|이고|이거나|\\b(?:and|or)\\b", update[3], re.I):
            raise ValueError("UPDATE는 하나의 일치 조건만 지원합니다.")
        if update[3].strip().lower() == "null":
            raise ValueError("UPDATE 조건에는 구체적인 값을 입력하세요.")
        return f"UPDATE {_ident(update[1].removesuffix('테이블'))}\nSET {_ident(update[4])} = {_literal(update[5], clean_ending=False)}\nWHERE {_ident(update[2])} = {_literal(update[3], clean_ending=False)};"
    return None


def answer(question):
    if len(question) < 4096 and re.search(
        "별|조인|join|추가|삽입|insert|변경|수정", question, re.I
    ):
        try:
            sql = _basic(question)
        except ValueError as exc:
            return {"text": str(exc)}
        if sql:
            return {
                "text": "SQL 초안 · 실행하지 않습니다."
                + (" ?에 순서대로 값을 바인딩하세요." if "?" in sql else ""),
                "example": sql,
                "language": "sql",
            }
    if not wants(question):
        return None
    try:
        question = (
            re.sub(
                r"\s*(?:(?:SQL|쿼리)\s*)?(?:작성해줘|작성해 주세요|작성|만들어줘)\s*$",
                "",
                question,
                flags=re.I,
            )
            if not re.match(r"(?i)\s*(?:SELECT|DELETE|UPDATE|INSERT)\b", question)
            else question
        )
        example, text = _build(question)
    except ValueError as exc:
        return {"text": str(exc)}
    result = {"text": text, "language": "sql"}
    if example:
        result["example"] = example
    return result
