"""Local traceback triage. Never execute the inspected source or open a log path directly."""

import ast
import re
import sqlite3
from contextlib import closing
from http import HTTPStatus
from pathlib import Path

from app.project import editor_file, editor_preview, list_python
from app.source_parse import parse_source

from engine import network_review
from engine.diagnostic_rules import DATABASE, RULES
from engine.file_merge import finalize_changes
from engine.incident_guide import GUIDES, VERIFY, evidence

FRAME = re.compile(r'File "([^"\n]+)", line (\d{1,8})(?:, in [^\n]*)?')
SHORT = re.compile(
    r'(?<!\S)([^\s"<>]{1,512}\.py)(?:\s*[:：,]\s*|\s+)(?:line\s*)?(\d{1,8})',
    re.IGNORECASE,
)
LINE = re.compile(
    r"(\d{1,8})\s*(?:라인|줄|행)|(?:라인|줄|행|line)\s*(\d{1,8})", re.IGNORECASE
)
ERROR = re.compile(
    r"(?<!\w)([A-Za-z_]\w{0,80}(?:Error|Exception|Warning)|"
    + "|".join(map(re.escape, RULES))
    + r")(?![a-zA-Z0-9_])"
)
STATUS = re.compile(
    r"""(?:status_?code["']?\s*[:=]\s*["']?|HTTP(?:/\d\.\d)?\s*[: ]\s*|\b)([45]\d\d)(?=\s*(?:Client Error|Server Error|오류|에러|Internal Server Error))|(?:status_?code["']?\s*[:=]\s*["']?|HTTP(?:/\d\.\d)?\s*[: ]\s*)([45]\d\d)\b""",
    re.IGNORECASE,
)
HTTP_HELP = {
    400: "필수 파라미터와 날짜 범위, 인코딩을 대조하세요.",
    401: "공식 인증 절차와 토큰 만료를 확인하세요.",
    403: "권한·서비스 정책을 확인하고 자동 재요청을 중단하세요.",
    404: "주소와 리소스 ID, API 버전 변경을 확인하세요.",
    405: "GET/POST 방식과 Allow 헤더를 대조하세요.",
    408: "요청 전송 시간과 연결 상태를 점검하세요.",
    409: "이미 등록된 데이터와 버전 충돌을 확인하세요.",
    413: "전송 크기를 줄여 배치로 분할하세요.",
    414: "인코딩된 URL 길이와 조회 조건 수를 줄이세요.",
    415: "Content-Type과 json/data 인자를 대조하세요.",
    422: "필드 자료형과 서버 유효성 검사 메시지를 확인하세요.",
    429: "호출을 중단하고 Retry-After와 서비스 할당량을 확인하세요.",
    500: "서버 내부 처리 실패를 뜻합니다. 정상 요청과 기간·옵션을 대조하고 요청 ID로 서버 로그를 확인하세요. 상태만으로 근본 원인은 확정할 수 없습니다.",
    502: "게이트웨이와 상위 서버의 응답 상태를 확인하세요.",
    503: "점검 공지와 Retry-After를 확인하세요.",
    504: "상위 서버 응답 지연입니다. 조회 기간과 호출량을 줄이세요.",
}
DETAIL = {
    "database is locked": "쓰기 트랜잭션과 미종료 커서를 확인하고 커밋 또는 롤백 후 닫으세요.",
    "no such table": "현재 연결한 DB 파일 경로와 스키마 초기화 여부를 확인하세요.",
    "unique constraint failed": "입력 데이터와 기존 DB의 유일 키를 비교하세요.",
    "length mismatch": "열 개수와 지정한 열 이름 수, 다중 헤더를 비교하세요.",
    "no objects to concatenate": "concat 이전 파일 목록과 기간 필터가 비었는지 확인하세요.",
    "cannot convert": "결측을 구분하고 변환할 열의 실제 자료형을 확인하세요.",
    "could not convert string to float": "천 단위 기호와 결측 표기를 구분하고 단위를 확인하세요.",
    "invalid literal for int": "정수 문자열인지 확인하고 소수점이나 빈 문자열을 구분하세요.",
    "not enough values to unpack": "분리된 필드 수와 좌변 변수 수, 빈 행을 확인하세요.",
    "too many values to unpack": "분리 기호가 데이터 내부에도 있는지, 반환값 개수를 확인하세요.",
    "nonetype": "함수 반환값 또는 HTML 선택 결과가 None인 경로를 먼저 처리하세요.",
    "truth value of a dataframe": "비어 있는지는 df.empty, 조건 집계는 any 또는 all을 사용하세요.",
    "truth value of a series": "복합 조건은 괄호와 & 또는 |로 결합하고 집계 여부를 정하세요.",
    "unexpected keyword argument": "설치된 버전의 함수 시그니처와 키워드 이름을 비교하세요.",
    "not callable": "함수 이름에 값이 재할당됐는지, 속성에 괄호를 붙였는지 확인하세요.",
    "not subscriptable": "대괄호 앞의 실제 타입과 함수 호출 누락을 확인하세요.",
    "invalid escape sequence": "정규식이면 원시 문자열의 적용 가능성을 확인하세요.",
    "certificate_verify_failed": "신뢰 CA와 서버 중간 인증서, 프록시 인증서 체인을 점검하세요.",
    "winerror 10061": "대상 프로세스 실행 여부와 포트 바인딩을 확인하세요.",
    "winerror 10060": "서버 접근 경로와 연결 제한 시간을 확인하세요.",
    "winerror 32": "파일을 점유한 프로그램과 열린 핸들을 확인하세요.",
    "errno 28": "저장 장치의 여유 공간과 할당량을 확인하세요.",
    "errno 24": "파일과 응답 객체를 with 블록으로 닫고 동시 작업 수를 줄이세요.",
    "errno 101": "네트워크 경로와 프록시 적용 여부를 확인하세요.",
}


def locate(root, focus, log):
    frames = [(m[1], int(m[2]), m.end()) for m in FRAME.finditer(log)]
    if not frames and (m := SHORT.search(log)):
        frames.append((m[1], int(m[2]), m.end()))
    if not frames:
        # JSON decoder positions refer to the response, not the Python source.
        positions = re.sub(
            r"line \d+ column \d+|fields in line \d+|at line \d+, column \d+",
            "",
            log,
            flags=re.IGNORECASE,
        )
        m = LINE.search(positions)
        return focus, int(m[1] or m[2]) if m else 0, "", ""
    paths = None
    for raw, number, end in reversed(frames[-50:]):
        name = raw.replace("\\", "/")
        if not name.lower().endswith(".py") or ".." in name.split("/"):
            continue
        if re.search(r"/(?:site-packages|dist-packages|lib/python[\d.]+|Lib)/", name):
            continue
        # Resolve exact paths first. Never substitute a different directory by basename.
        local = Path(root).resolve().as_posix().rstrip("/") + "/"
        rel = (
            name[len(local) :] if name.casefold().startswith(local.casefold()) else name
        )
        if re.match(r"^[a-zA-Z]:/", rel):
            parts = rel.split("/")
            anchors = [
                i
                for i, part in enumerate(parts)
                if part.casefold() == Path(root).name.casefold()
            ]
            if len(anchors) != 1:
                continue
            rel = "/".join(parts[anchors[0] + 1 :])
        if rel.startswith("/") or ":" in rel:
            continue
        if "/" in rel or name != rel:
            try:
                editor_file(root, rel)
            except (ValueError, OSError):
                continue
            matches = [rel]
        else:
            if paths is None:
                paths = list_python(root, limit=20001)
            matches = [
                p for p in paths if p.split("/")[-1].casefold() == rel.casefold()
            ]
            if len(matches) > 1 or len(paths) > 20000:
                return (
                    "",
                    number,
                    "",
                    "경로가 모호합니다. 프로젝트 상대 경로를 지정하세요.",
                )
        if matches:
            tail = log[end : end + 4096].split("\n", 2)
            sample = (
                tail[1].strip()
                if len(tail) > 1 and tail[1].startswith((" ", "\t"))
                else ""
            )
            return matches[0], number, "" if sample.startswith("File ") else sample, ""
    return "", frames[-1][1], "", "프로젝트에서 로그의 파일을 확인하지 못했습니다."


def describe(source, number, kind):
    tree = parse_source(source)
    nodes = [
        n
        for n in ast.walk(tree)
        if getattr(n, "lineno", 0) <= number <= (getattr(n, "end_lineno", 0) or 0)
    ]
    funcs = [
        n.name for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]
    notes = ["함수 · " + funcs[-1]] if funcs else []
    variables = {
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }
    stores = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Name)
        and isinstance(n.ctx, ast.Store)
        and n.id in variables
        and n.lineno < number
    ]
    imports = []
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Import, ast.ImportFrom))
            and node.lineno < number
            and (
                any((a.asname or a.name.split(".")[0]) in variables for a in node.names)
            )
        ):
            imports.append(str(node.lineno))
    if imports:
        notes.append("관련 import 후보 · " + ", ".join(imports[:5]) + "행")
    if stores:
        notes.append(
            "앞선 할당 후보 · "
            + ", ".join(
                f"{n.id} {n.lineno}행"
                for n in sorted(stores, key=lambda x: x.lineno)[-5:]
            )
        )
    line = source.splitlines()[number - 1]
    if kind == "KeyError":
        if re.search(r"\bdf\w*\s*[.\[]|\.loc\[", line):
            notes.append(
                "DataFrame 후보 · df.columns에서 BOM, 공백, 헤더 위치를 대조하세요."
            )
        elif "codelist" in line.lower():
            notes.append(
                "코드표 후보 · codelist.csv의 신규 코드, 선행 0과 문자열 타입을 확인하세요."
            )
        elif ".json(" in line or re.search(r"\b(data|payload|result)\[", line):
            notes.append(
                "API 응답 후보 · 오류 응답과 정상 응답의 최상위 키를 비교하세요."
            )
    if not kind:
        if any(isinstance(n, ast.Subscript) for n in nodes):
            notes.append(
                "인덱싱 구문 · 키 존재 여부와 자료 길이, None 여부를 확인하세요."
            )
        if any(
            isinstance(n, ast.BinOp)
            and isinstance(n.op, (ast.Div, ast.FloorDiv, ast.Mod))
            for n in nodes
        ):
            notes.append("나눗셈 구문 · 분모가 0인지 확인하세요.")
    if ".json(" in line:
        notes.append(
            "JSON 변환 전에 HTTP 상태와 Content-Type, 빈 본문을 확인하세요. HTML 로그인 화면일 수도 있습니다."
        )
    if "selenium" in source and kind.endswith("Exception"):
        notes.append(
            "기존 das_common.py의 대기 및 클릭 함수와 현재 프레임을 대조하세요."
        )
    return notes


def suggest(result, source, path, number, kind):
    # Only propose local, statically verifiable edits. No code execution.
    rows = source.splitlines(keepends=True)
    old = rows[number - 1].rstrip("\r\n")
    new = old
    if kind == "SyntaxError" and re.fullmatch(
        r"\s*(?:(?:if|elif|while|for|def|class|with)\s+[^#]+|else|try|finally)", old
    ):
        try:
            parse_source(source)
        except SyntaxError as exc:
            if exc.lineno != number or "expected ':'" not in exc.msg:
                return
        else:
            return
        if not old.rstrip().endswith(":"):
            new = old.rstrip() + ":"
    elif kind == "JSONDecodeError" and (
        m := re.fullmatch(r"(\s*)\w+\s*=\s*(\w+)\.json\(\)", old)
    ):
        indent, var = m.groups()
        tree = parse_source(source)
        if not any(
            isinstance(n, ast.Assign)
            and n.lineno == number
            and isinstance(n.value, ast.Call)
            and isinstance(n.value.func, ast.Attribute)
            and n.value.func.attr == "json"
            for n in ast.walk(tree)
        ):
            return
        unit = "\t" if indent.endswith("\t") else "    "
        prior = "".join(rows[: number - 1]).rstrip().splitlines()
        if prior and re.match(
            rf"^{re.escape(indent + var)}\s*=\s*requests\.(get|post|request)\(",
            prior[-1],
        ):
            new = (
                f"{indent}{var}.raise_for_status()\n{indent}if not {var}.content.strip():\n"
                f"{indent}{unit}raise ValueError('빈 API 응답')\n" + old
            )
    if new == old:
        return
    start = sum(map(len, rows[: number - 1]))
    compile(source[:start] + new + source[start + len(old) :], path, "exec")
    p = finalize_changes(source, path, "", [(start, start + len(old), old, new)])
    if p["diff"]:
        result.update(
            target=path,
            diff=p["diff"],
            merge_changes=p["changes"],
            merge_spans=p["spans"],
            merge_warnings=p["warnings"],
        )


ACTIONS = (
    "해결 확인",
    "헤더·키·컬럼 수정",
    "입력값·기간 수정",
    "응답 상태·빈 본문 검사",
    "경로·권한 수정",
    "대기 조건·선택자 변경",
    "환경·패키지 조정",
    "문법·들여쓰기 수정",
    "서버 정상화",
    "기타",
)


def history(db, key, action=None):
    if action is not None and (
        type(action) is not int or not 0 <= action < len(ACTIONS)
    ):
        raise ValueError("해결 방법을 확인하세요.")
    with closing(sqlite3.connect(db, timeout=1)) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS resolutions (signature TEXT, action INTEGER, hits INTEGER, PRIMARY KEY(signature,action))"
        )
        if action is not None:
            conn.execute(
                "INSERT INTO resolutions VALUES (?,?,1) ON CONFLICT(signature,action) DO UPDATE SET hits=hits+1",
                (key, action),
            )
        return [
            (ACTIONS[i], n)
            for i, n in conn.execute(
                "SELECT action,hits FROM resolutions WHERE signature=? ORDER BY hits DESC,action",
                (key,),
            )
        ]


# Evidence in the log takes precedence over speculation about source defects.
def incident(kind, code, log, line):
    def seen(pattern):
        return re.search(pattern, log, re.IGNORECASE) is not None

    if code or kind in {"HTTPError", "HTTPStatusError"}:
        return (
            "통신",
            "오류 응답이 입수·파싱에 영향을 줬을 수 있습니다.",
            "실패한 시각·기간·옵션을 직전 성공 요청과 비교하세요. 오류 본문을 정상 파일로 저장하지 마세요.",
        )
    if kind in {
        "SSLError",
        "SSLCertVerificationError",
        "ProxyError",
        "NameResolutionError",
        "gaierror",
    } or seen(r"CERTIFICATE_VERIFY_FAILED|getaddrinfo failed|인증서 검증 실패"):
        return (
            "연결 환경",
            "서버와의 연결 준비 단계에서 문제가 발생했을 수 있습니다.",
            "동일 PC의 브라우저와 실행 환경에서 DNS·프록시·인증서 체인을 비교하세요. 인증서 검증은 유지하세요.",
        )
    if kind in {
        "ReadTimeout",
        "ConnectTimeout",
        "ConnectionError",
        "MaxRetryError",
        "ConnectionResetError",
        "ConnectionRefusedError",
        "ChunkedEncodingError",
        "IncompleteRead",
        "RemoteDisconnected",
    } or seen(
        r"read timed out|connection (?:reset|refused|aborted)|통신\s*(?:실패|오류|에러)|네트워크\s*오류"
    ):
        return (
            "통신",
            "서버 지연이나 연결 중단으로 응답 수신에 실패했을 수 있습니다.",
            "같은 시각 다른 기관도 실패했는지 확인하세요. 한 기관만 실패하면 해당 사이트 공지와 동일 조건의 소량 조회 결과를 비교하세요. 전송 중단 시 부분 파일을 분리하세요.",
        )
    if seen(r"\.crdownload\b|\.part\b|다운로드\s*(?:미완료|도중|중단)"):
        return (
            "다운로드",
            "다운로드가 끝나기 전에 파일을 읽었거나 전송이 중단됐을 수 있습니다.",
            "브라우저 다운로드 상태와 파일 크기 변화를 확인하세요. 임시 확장자가 사라지고 최종 파일이 생성된 뒤 파싱하세요. 확장자만 바꾸지 마세요.",
        )
    if kind == "FileNotFoundError" or seen(
        r"파일.{0,16}(?:안\s*받|못\s*받|없음|미수신|미입수|누락|안\s*내려|안\s*됨)|(?:다운로드|입수)\s*(?:실패|안\s*됨|안\s*돼)|no such file or directory"
    ):
        return (
            "파일 확인",
            "지정한 위치에 파일이 없거나 예상 이름과 다를 수 있습니다. 다운로드 실패로 단정할 수 없습니다.",
            "선행 입수 작업의 종료 시각·성공 로그를 먼저 확인하세요. 실제 저장 폴더에서 날짜·옵션·확장자와 중복 이름 (1)을 비교하세요. 원본이 정상일 때만 파싱을 다시 실행하세요.",
        )
    if kind in {"PermissionError", "BlockingIOError"} or seen(r"WinError 32"):
        return (
            "파일 접근",
            "파일 잠금 또는 실행 계정 권한 문제일 수 있습니다.",
            "해당 파일을 연 Excel이나 다른 입수 작업이 있는지 확인하고 예약 실행 계정의 폴더 권한을 비교하세요.",
        )
    if seen(r"(?<![\d.])0\s*(?:바이트|bytes?\b)|빈\s*(?:파일|응답)"):
        return (
            "원본 응답",
            "로그에 빈 파일 또는 빈 응답이 표시됐습니다. 정상적인 데이터 미공표와 수신 실패를 구분해야 합니다.",
            "직전 정상본을 보존하고 해당 날짜의 공표 일정과 같은 조건의 수동 조회를 확인하세요. 원본이 0바이트면 파싱을 중지하고 수신이 끝난 뒤 재확인하세요.",
        )
    if kind in {
        "EmptyDataError",
        "BadZipFile",
        "BadZipfile",
        "JSONDecodeError",
        "XMLSyntaxError",
        "ParseError",
        "InvalidFileException",
        "XLRDError",
        "ContentTypeError",
    } or seen(r"text/html.{0,20}(?:오류|반환)"):
        return (
            "원본 응답",
            "빈 결과, 불완전한 다운로드 또는 로그인·점검 HTML이 원본 대신 반환됐을 수 있습니다.",
            "직전 정상본과 크기·수정일·첫 부분을 로컬에서 비교하세요. 응답 상태와 Content-Type을 확인하고 0바이트 또는 오류 화면이면 파싱을 멈추세요. 미공표·휴일 여부도 확인하세요.",
        )
    if kind in {
        "NoSuchElementException",
        "StaleElementReferenceException",
        "ElementClickInterceptedException",
        "ElementNotInteractableException",
        "NoSuchFrameException",
        "TimeoutException",
        "UnexpectedAlertPresentException",
        "NoSuchWindowException",
    } or seen(
        r"no such element|unable to locate element|element click intercepted|stale element reference|(?:엘리먼트|요소|버튼|클릭).{0,18}(?:실패|오류|안\s*됨|안\s*돼|안\s*눌|못\s*찾|없음)"
    ):
        return (
            "화면 조작",
            "예상한 조회 화면 또는 조작 가능한 상태에 도달하지 못했을 수 있습니다.",
            "같은 메뉴를 직접 열어 세션 만료·공지 팝업·로딩 지연을 먼저 확인하세요. 창과 iframe이 맞으면 기존 ID·표시 문구·활성 상태를 비교하세요. 수동 조회도 실패하면 사이트 복구 여부를 먼저 확인하세요.",
        )
    if (
        kind
        in {
            "ParserError",
            "CSVError",
            "UnicodeDecodeError",
            "KeyError",
            "IndexError",
            "StopIteration",
        }
        or seen(r"파싱\s*(?:실패|오류|에러)|no tables found|no columns to parse")
        or (
            kind == "AttributeError"
            and "NoneType" in log
            and any(x in line for x in (".find(", ".select", ".text", ".get_text"))
        )
    ):
        return (
            "파싱",
            "조회 결과가 없거나 공급처의 필드·헤더·표 구조가 바뀌었을 수 있습니다.",
            "같은 옵션의 직전 정상 원본과 행 수, 헤더 위치, 필드명, 인코딩을 비교하세요. 특정 날짜만 비면 공표 일정을 확인하고 누락값을 0으로 채우지 마세요.",
        )
    return None


def diagnose(root, db, body):
    log = str(body.get("log", "")).replace("\r\n", "\n")
    if len(log) > 500000:
        raise ValueError("로그가 너무 깁니다. 마지막 traceback을 선택하세요.")
    focus = str(body.get("focus", ""))
    if not focus.lower().endswith(".py"):
        focus = ""
    log = re.sub(r"\x1b\[[0-9;]*m", "", log)
    earlier, _, log = log.rpartition("Traceback (most recent call last):")
    previous_errors = re.findall(
        r"(?m)^(?:[\w.]+\.)?([a-zA-Z]+(?:Error|Exception|Timeout)):", earlier
    )
    previous_kind = next((v for v in reversed(previous_errors) if v in RULES), "")
    matches = list(ERROR.finditer(log))
    exc = [m for m in matches if log[m.end() : m.end() + 1] == ":"]
    kind = (exc or matches)[-1][1] if matches else ""
    vendor = re.search(r"ORA-\d{5}|SQLSTATE[ :\[]+([0-9A-Z]{5})", log, re.IGNORECASE)
    dbcode = (
        (("SQLSTATE " + vendor[1]) if vendor[1] else vendor[0]).upper()
        if vendor
        else ""
    )
    if re.search(r"(?m)^_?csv\.Error:", log):
        kind = "CSVError"
    if re.search(r"(?m)^re\.error:", log):
        kind = "PatternError"
    if dbcode in DATABASE:
        kind = dbcode
    statuses = list(STATUS.finditer(log))
    status = statuses[-1] if statuses else None
    code = int(status[1] or status[2]) if status else 0
    low = log.casefold()
    details = [v for k, v in DETAIL.items() if k in low]
    if not (
        incident(kind, code, log, "")
        or body.get("explicit")
        or kind
        or code
        or details
        or FRAME.search(log)
        or SHORT.search(log)
        or LINE.search(log)
    ):
        return {"matched": False}
    path, number, sample, warning = locate(root, focus, log)
    result = {"matched": True}
    notes = []
    facts = evidence(log, kind)
    if previous_kind and previous_kind != kind:
        facts.append(
            f"앞선 예외 · {previous_kind} — {RULES[previous_kind][0]}. 마지막 예외가 복구 과정에서 발생했는지도 확인하세요."
        )
    if status and "status" in status[0].lower():
        facts.append(
            f"본문 상태값 {code}이 기록됐습니다. 실제 HTTP 상태는 응답 헤더에서 별도로 확인하세요."
        )
    source = ""
    if path and (number or (body.get("review") and network_review.diagnosis(log))):
        try:
            view = editor_preview(Path(root), path)
            if view["editable"] and not view["clipped"]:
                source = (
                    body.get("source", view["code"]) if path == focus else view["code"]
                )
        except (OSError, ValueError):
            pass
    if not isinstance(source, str):
        raise TypeError("현재 코드 형식을 확인하세요.")
    lines = source.splitlines()
    if number and path:
        notes.append(f"로그 위치 · {path} {number}행")
        if sample and not (
            number <= len(lines) and lines[number - 1].strip() == sample
        ):
            hits = [i for i, s in enumerate(lines, 1) if s.strip() == sample]
            if len(hits) == 1:
                number = hits[0]
                notes.append(f"코드 이동 감지 · 현재 {number}행 후보, 수정 제안 보류")
            else:
                number = 0
                notes.append("로그와 현재 코드 불일치 · 위치를 확정할 수 없습니다.")
            sample = ""
        if 0 < number <= len(lines):
            result.update(path=path, line=number, anchor=lines[number - 1])
            try:
                notes.extend(describe(source, number, kind))
            except SyntaxError as err:
                notes.append(f"현재 문법 오류 · {err.lineno}행 {err.msg}")
                if not kind:
                    kind = "SyntaxError"
            except (ValueError, RecursionError):
                notes.append("코드 구조 분석 보류")
            if sample and path == focus and body.get("review"):
                try:
                    suggest(result, source, path, number, kind)
                except (SyntaxError, ValueError, RecursionError):
                    notes.append("수정안 검증 실패 · 직접 확인하세요.")
        elif number:
            notes.append("현재 파일에서 해당 줄을 읽을 수 없습니다.")
    if number and not path and not warning:
        notes.append("해당 Python 파일을 열거나 파일명과 줄 번호를 함께 입력하세요.")
    if number and not path and warning:
        notes.append(f"로그에 표시된 위치 · {number}행")
    if warning:
        notes.append(warning)
    cause, fix = RULES.get(
        kind,
        (
            "예외명만으로 원인을 확정할 수 없습니다.",
            "마지막 예외 메시지와 실행 당시 코드가 포함된 traceback을 확인하세요.",
        ),
    )
    if kind in DATABASE:
        cause, fix = "데이터베이스에서 반환한 오류입니다.", DATABASE[kind]
    if code:
        label = (
            HTTPStatus(code).phrase
            if code in HTTPStatus._value2member_map_
            else "비표준 상태"
        )
        details.insert(
            0,
            f"HTTP {code} {label} · "
            + HTTP_HELP.get(code, "요청 조건과 서버 상태 기록을 대조하세요."),
        )
        if not kind:
            kind = f"HTTP {code}"
            cause = "응답에 오류 상태가 표시되었습니다."
            fix = "실제 HTTP 상태와 본문 오류 코드를 구분해서 확인하세요."
    key = (
        kind
        if kind in RULES or kind in DATABASE or code and kind == f"HTTP {code}"
        else ""
    )
    if key:
        result["signature"] = key
        result["actions"] = ACTIONS
        try:
            previous = history(db, key)
            if previous:
                notes.append(
                    "동일 유형 해결 이력 · "
                    + ", ".join(f"{label} {count}회" for label, count in previous[:3])
                )
        except sqlite3.Error:
            notes.append("이력 조회 불가")
    stage = incident(kind, code, log, result.get("anchor", ""))
    if stage:
        label, possible, action = stage
        result["stage"] = label
        cause = (cause.rstrip(".") + ". " if kind else "") + possible
        details.insert(1 if code else 0, action)
        if not kind:
            fix = "실패 시각과 마지막 오류 메시지를 확인하고 정상 파일을 보존하세요."
    if (
        body.get("review")
        and source
        and network_review.diagnosis(log)
        and (not number or result.get("line"))
    ):
        bounds = None
        if result.get("line"):
            start = sum(map(len, source.splitlines(keepends=True)[: number - 1]))
            bounds = (start, start + len(lines[number - 1]))
        review = network_review.review(log, source, bounds, editing=True)
        notes.extend(
            part
            for part in review.split("\n\n")
            if part.startswith(("원문 ", "검증 방법", "입수 검증"))
        )
    if not body.get("review"):
        # Keep operational checks under the action heading, separate from facts.
        for note in notes[:]:
            if note.startswith(("JSON 변환 전에", "기존 das_common.py")):
                notes.remove(note)
            elif "후보 · " in note and not note.startswith(
                ("앞선 할당", "관련 import")
            ):
                details.insert(0, note)
                notes.remove(note)
    if result.get("diff"):
        notes.append(
            "수정안은 구문만 검증했습니다. 예외처리는 서버 원인 자체를 해결하지 않습니다."
        )
    guide = GUIDES.get(kind)
    if guide:
        cause, check = guide
        details.insert(1 if code else 0, check)
    elif stage and kind in RULES and RULES[kind][0] in cause:
        cause = cause.replace(RULES[kind][0] + ". ", RULES[kind][0] + ".\n")
    if code and kind in GUIDES:
        cause += f" 함께 기록된 상태값 {code} 때문에 정상 데이터 대신 오류 본문을 받았는지 확인하세요."
    if result.get("stage") == "통신" and code in (502, 503, 504, 500):
        details.insert(
            1,
            "같은 조회가 어제는 성공했고 오늘 전체 옵션에서 실패한다면 점검 공지를 확인하세요. 특정 기간만 실패하면 해당 기간의 데이터와 조회량을 비교하세요.",
        )
    if kind == "KeyError" and "codelist" in result.get("anchor", "").lower():
        details.insert(
            0,
            "코드표 대조 · 입수 원본에만 새 항목이 있으면 기관의 분류표 변경을 확인하세요. 기존 코드를 임의로 대입하지 마세요.",
        )
    if kind == "PermissionError" and "winerror 32" in low:
        cause = "Windows에서 다른 프로세스가 파일을 사용 중이라고 보고했습니다. 읽기나 교체 요청이 거부된 상태입니다."
    actions = list(dict.fromkeys(details[:5] + [fix]))
    verify = VERIFY.get(result.get("stage"))
    result["text"] = (
        "로컬 오류 진단 · "
        + (" · ".join(filter(None, (result.get("stage"), kind))) or "위치 검토")
        + " · AI 미사용\n"
        + "\n".join(
            n
            for n in notes
            if body.get("review")
            or not n.startswith(("앞선 할당 후보", "관련 import 후보"))
        )
        + (
            "\n\n로그에서 확인한 내용\n" + "\n".join("• " + fact for fact in facts)
            if facts
            else ""
        )
        + "\n\n오류 원인\n"
        + cause
        + "\n\n해결 방법\n"
        + "\n".join(f"{i}. {v}" for i, v in enumerate(actions, 1))
        + ("\n\n복구 확인\n" + verify if verify else "")
    )
    return result
