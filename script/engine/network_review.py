"""Read-only diagnosis from explicit log evidence and the submitted Python buffer."""
import ast
import re

from app.source_parse import parse_source
from engine.file_merge import wants_edit

MARKER = "참고 실행 오류 로그 (데이터):"
LOG = re.compile(r"Traceback \(most recent call last\)|\b[\w.]{0,100}(?:Error|Exception|Timeout):", re.I)
STATUS = re.compile(r"\b(?:HTTP(?:/\d(?:\.\d)?)?|status(?:_code)?|HTTPError|응답 코드)\s*[:=]?\s*([45]\d\d)(?![0-9A-Za-z_])|\b([45]\d\d)\s+(?:Client Error|Server Error|Too Many Requests|Bad Gateway|Service Unavailable|Gateway Timeout|Forbidden|Unauthorized|Not Found|Internal Server Error)", re.I)
CAUSES = (
    (r"CERTIFICATE_VERIFY_FAILED|SSLError|인증서 검증 실패", "인증서 검증 또는 TLS 연결 오류", "인증서 체인, PC 시각과 사내 프록시의 신뢰 인증서를 확인하세요. 인증서 검증은 유지하세요."),
    (r"NameResolutionError|getaddrinfo failed|Failed to resolve", "도메인 이름 조회 실패", "호스트 이름과 DNS, 사내망 연결을 확인하세요."),
    (r"ConnectionRefusedError|WinError 10061|Connection refused", "연결 거부", "대상 포트와 서비스 실행 상태, 방화벽을 확인하세요."),
    (r"ReadTimeout|Read timed out", "응답 읽기 시간 초과", "서버 응답 지연과 전송 구간 지연을 구분하려면 같은 조건의 응답 시간과 조회 범위를 비교하세요."),
    (r"ConnectTimeout|Connection timed out", "연결 시간 초과", "대상 주소와 포트, 프록시 및 방화벽을 먼저 확인하세요."),
    (r"TimeoutError|requests\.exceptions\.Timeout|시간 초과", "시간 초과", "연결 단계인지 응답을 기다리는 단계인지 마지막 예외를 확인하세요."),
    (r"ConnectionResetError|WinError 10054|Connection aborted", "연결 도중 끊김", "서버나 중간 프록시에서 연결이 종료된 시점과 요청 빈도를 확인하세요."),
    (r"ConnectionError|Max retries exceeded|네트워크\s*오류", "네트워크 연결 오류", "마지막 하위 예외와 접속 주소, 프록시 설정을 확인하세요."),
)


def diagnosis(log):
    log = log.split(MARKER, 1)[-1]
    trace = log.rsplit("Traceback (most recent call last):", 1)[-1]
    # The final exception takes precedence over earlier HTTP responses.
    exceptions = [line for line in trace.splitlines() if LOG.match(line.strip())]
    if exceptions and any(re.search(pattern, exceptions[-1], re.I) for pattern, _reason, _tip in CAUSES):
        trace = exceptions[-1]
    status = list(STATUS.finditer(trace))
    if status:
        number = int(next(x for x in status[-1].groups() if x))
        if number == 429:
            tip = "요청 한도를 확인하고 Retry-After가 있으면 해당 시간만큼 기다리세요."
        elif number >= 500:
            tip = "서버 또는 중간 게이트웨이의 오류 응답입니다. 발생 시각과 요청 식별자로 서버 기록을 대조하세요."
        elif number in (401, 403):
            tip = "인증 만료와 접근 권한을 확인하세요. 같은 요청을 반복해도 해결되지 않을 수 있습니다."
        elif number == 404:
            tip = "API 경로와 요청한 자료의 존재 여부를 확인하세요."
        else:
            tip = "요청 방식, 필수 파라미터 및 응답 본문의 오류 사유를 확인하세요."
        return f"HTTP {number} 응답", tip
    for pattern, reason, tip in CAUSES:
        if re.search(pattern, trace, re.I):
            return reason, tip
    return None


def review(question, source, bounds=None, *, editing=False):
    reason = diagnosis(question)
    if not reason:
        return ""
    title, tip = reason
    lines = [f"로그 진단 · {title}", tip]
    if not title.startswith("HTTP"):
        lines.append("이 로그만으로 API 서버 장애를 확정할 수 없습니다.")
    try:
        tree = parse_source(source)
    except (SyntaxError, ValueError, RecursionError):
        tree = None
    if tree:
        first, last = (1, len(source.splitlines()))
        if bounds:
            first = source.count("\n", 0, bounds[0]) + 1
            last = source.count("\n", 0, bounds[1]-1) + 1
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        calls = []
        aliases = {"requests", "httpx", "session", "client"}
        for node in parents:
            if isinstance(node, ast.Import):
                aliases.update(a.asname or a.name for a in node.names if a.name in {"requests", "httpx"})
        for node in parents:
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if not (node.lineno <= last and node.end_lineno >= first):
                continue
            if getattr(node.func.value, "id", "") in aliases and node.func.attr in {"get", "post", "put", "delete", "patch", "request", "head"}:
                calls.append(node)
        for call in sorted(calls, key=lambda n: n.lineno)[:3]:
            issues = []
            if not any(k.arg in (None, "timeout") for k in call.keywords):
                issues.append("호출에 timeout이 명시되지 않았습니다. 세션 기본값을 확인하고 연결·읽기 제한을 구분하세요.")
            if call.func.attr in {"post", "patch"}:
                issues.append("서버 처리 후 응답만 끊겼을 수 있습니다. 중복 처리 방지 수단이 없다면 자동 재전송하지 마세요.")
            assignment = parents.get(call)
            if isinstance(assignment, ast.Assign) and len(assignment.targets) == 1 and isinstance(assignment.targets[0], ast.Name):
                name = assignment.targets[0].id
                container = parents.get(assignment)
                statements = getattr(container, "body", ())
                if isinstance(statements, list) and assignment in statements:
                    index = statements.index(assignment)
                    if index + 1 < len(statements):
                        next_stmt = statements[index + 1]
                        if any(isinstance(expr, ast.Attribute) and getattr(expr.value, "id", "") == name
                               and expr.attr in {"json", "text", "content"} for expr in ast.walk(next_stmt)):
                            issues.append(f"{next_stmt.lineno}행에서 바로 응답 본문을 사용합니다. 오류 페이지가 정상 데이터로 처리되지 않도록 상태 코드와 내용 형식을 먼저 확인하세요.")
            current = call
            handlers = []
            while current in parents:
                parent = parents[current]
                if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    break
                if isinstance(parent, ast.Try) and current in parent.body:
                    handlers.extend(parent.handlers)
                current = parent
            if not handlers:
                issues.append("호출을 감싼 예외 처리가 보이지 않습니다. 상위 호출자에서 처리하는지 확인하고 시간 초과와 연결 실패를 구분하세요.")
            elif any(isinstance(h.body[0], ast.Pass) and len(h.body) == 1 for h in handlers):
                issues.append("예외를 pass로 무시하는 경로가 있습니다. 실패한 요청과 사유를 기록하세요.")
            if issues:
                lines.append(f"원문 {call.lineno}행 · " + " ".join(issues))
        if len(calls) > 3:
            lines.append("요청 호출 중 앞 3개를 점검했습니다.")
        if not calls:
            lines.append("선택 범위에서 직접 요청하는 위치를 특정하지 못했습니다. 호출 함수와 예외 처리 구간을 함께 확인하세요.")
    else:
        lines.append("원문의 구문을 분석하지 못해 로그만 진단했습니다.")
    if re.search(r"월별|년월|연월|month|yyyymm|\bym\b", source, re.I):
        lines.append("입수 검증 · 실패한 월을 정상 입수로 저장하지 말고 재처리 대상으로 남기세요.")
    else:
        lines.append("검증 방법 · 정상 응답과 오류 응답을 각각 넣어 실패 시 빈 결과로 기존 파일을 덮어쓰지 않는지 확인하세요.")
    if not editing:
        lines.append("원문은 변경하지 않았습니다. 수정안이 필요하면 ‘일부 선택 · 병합’을 누르고 로그와 함께 ‘예외처리 코드를 수정해줘’라고 요청하세요.")
    return "\n\n".join(lines)


def check_only(question):
    task = question.split(MARKER, 1)[0]
    # Never treat a source line quoted in a traceback as an editing instruction.
    match = LOG.search(task)
    if match:
        task = task[:match.start()] + "\n" + "\n".join(
            line for line in task[match.start():].splitlines() if re.search("해줘|해주세요|고쳐|바꿔|수정해", line)
        )
    if re.search(r"(?:수정|개선|변경|처리|추가|보완|고쳐|바꿔|구현)\s*(?:해|해줘|해주세요|줘|부탁)", task) and not re.search("수정하지|설명만|검토만|분석만", task):
        return False
    return not wants_edit(task) and not re.search(r"코드\s*(?:예시|작성)|예제|비교|번역|리팩|테스트|정규식|샘플|상세|자세|AI로", task, re.I)


# A copied response may be a fragment or a JavaScript object, not valid JSON.
BODY_STATUS = re.compile(
    r"""(?<!\w)["']?status_?code["']?\s*[:=]\s*["']?([45]\d{2})\b""", re.I
)
CAUSE_QUERY = re.compile(r"원인|이유|왜|무슨|뜻|의미|어떤\s*(?:오류|에러)|설명|해결|진단|확인해|뭐야|뭔가|뭔지|에러\s*\?|오류\s*\?", re.I)
DATA_TASK = re.compile(
    r"비교|파싱|파서|추출|변환|예제|샘플|정규식|json\.loads|JSON\s*(?:문법|형식|키)|"
    r"(?:코드|함수|예외\s*처리)\s*(?:를\s*)?(?:작성|생성|수정|만들|보여|구현|짜|추가)|"
    r"코드로|수정해|고쳐|구현해|만들어", re.I
)


def response_explanation(question, sample=""):
    """Explain a single reported API failure without guessing the transport status."""
    if not isinstance(question, str) or not isinstance(sample, str):
        return None
    if not CAUSE_QUERY.search(question) or DATA_TASK.search(question):
        return None
    text = question + "\n" + sample
    reported = set(BODY_STATUS.findall(text))
    http = {a or b for a, b in STATUS.findall(text)}
    codes = reported | http
    if not codes and re.search(r"\binternal server error\b", text, re.I):
        codes.add("500")
    if not codes:
        codes.update(re.findall(r"(?<!\w)([45]\d\d)\s*(?:에러|오류)", text))
    if len(codes) != 1:
        return None
    number = codes.pop()
    if number == "500":
        explanation = (
            "500 · 서버 내부 오류\n\n서버가 요청을 처리하던 중 예상하지 못한 문제가 생겼다는 뜻입니다. "
            "서버 프로그램 예외, 데이터베이스 오류, 연동 서비스 장애 등이 가능한 원인입니다. "
            "이 응답만으로 정확한 원인을 확정할 수 없습니다."
        )
    else:
        title, tip = diagnosis("HTTP " + number)
        explanation = f"{title}의 의미\n\n{tip}"
    if reported:
        explanation += ("\n\n응답 본문의 statusCode와 실제 HTTP 상태는 다를 수 있습니다. "
                        "F12 → 네트워크 → 해당 요청 → 헤더에서 상태 코드를 확인하세요. "
                        "HTTP가 200이어도 본문이 실패를 표시하면 정상 입수로 처리하지 마세요.")
    if number == "500":
        explanation += (
            "\n\n확인 순서\n1. 정상 요청과 URL, 요청 방식, 날짜 범위, 필수 파라미터를 비교하세요."
            "\n2. 특정 월만 실패하면 해당 기간의 데이터나 조회량을 확인하세요. 모든 기간이 실패하면 서비스 장애 공지를 확인하세요."
            "\n3. 반복되면 발생 시각과 요청 식별자를 API 담당자에게 전달해 서버 로그 확인을 요청하세요."
        )
    return {"text": explanation, "local": True, "network_review": True}
