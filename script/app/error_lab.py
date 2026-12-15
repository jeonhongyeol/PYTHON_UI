"""Offline code explanation and traceback analysis. Nothing is executed."""
import re
from pathlib import Path

from app.crawl_review import Program
from app.edit_rules import diagnosis, suggest, syntax_error

FRAME = re.compile(r'File "(?P<path>[^"]+)", line (?P<line>\d+)')
EXCEPT = re.compile(r"^(\w+(?:Error|Exception|Warning)):\s*(.*)$", re.M)
TRACE = re.compile(r"Traceback \(most recent call last\)")

HINTS = {
    "SyntaxError": "문법 오류입니다. 콜론, 괄호, 들여쓰기, 따옴표를 확인하세요.",
    "IndentationError": "들여쓰기가 맞지 않습니다. 탭과 공백이 섞였는지 보세요.",
    "NameError": "정의되지 않은 이름을 썼습니다. import와 변수 이름을 확인하세요.",
    "AttributeError": "객체에 없는 속성이나 메서드를 호출했습니다. None 여부도 확인하세요.",
    "TypeError": "인자 개수나 형이 맞지 않습니다. 함수 정의와 호출을 비교하세요.",
    "ValueError": "값은 맞는 형이지만 허용되지 않습니다. 빈 목록, 잘못된 형식을 확인하세요.",
    "KeyError": "딕셔너리에 없는 키입니다. get()이나 in으로 존재를 확인하세요.",
    "IndexError": "인덱스가 범위를 벗어났습니다. 길이와 빈 목록을 확인하세요.",
    "FileNotFoundError": "경로가 없습니다. 상대 경로와 실행 위치를 확인하세요.",
    "TimeoutError": "응답이 늦습니다. 타임아웃 초를 늘리거나 재시도를 넣으세요.",
    "ConnectionError": "연결에 실패했습니다. 주소, 방화벽, VPN을 확인하세요.",
    "JSONDecodeError": "JSON 형식이 아닙니다. 응답 본문이 HTML이나 빈 값인지 확인하세요.",
}


def wants_analysis(question, code=""):
    blob = f"{question}\n{code}"
    if TRACE.search(blob):
        return True
    folded = re.sub(r"\s+", "", question.casefold())
    keys = ("traceback", "에러", "오류", "exception", "원인", "왜안돼", "왜안되", "고쳐줘", "수정해줘")
    return any(key in folded for key in keys)


def wants_explain(question):
    folded = re.sub(r"\s+", "", question.casefold())
    return any(word in folded for word in ("설명", "뭐하는", "역할", "동작", "무엇을", "어떻게동작", "코드설명"))


def _relative(root, path_text):
    root = Path(root).resolve()
    path = Path(path_text)
    if not path.is_absolute():
        candidate = root / path_text
        if candidate.is_file():
            return candidate.relative_to(root).as_posix()
        return path_text.replace("\\", "/")
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.name


def _read_snippet(root, rel, line, radius=3):
    file = Path(root) / rel
    if not file.is_file():
        return ""
    try:
        rows = file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    index = max(line - 1, 0)
    start = max(index - radius, 0)
    end = min(index + radius + 1, len(rows))
    lines = []
    for number in range(start, end):
        prefix = ">" if number == index else " "
        lines.append(f"{prefix} {number+1:4d} | {rows[number]}")
    return "\n".join(lines)


def parse_traceback(text):
    frames = [(int(match["line"]), match["path"]) for match in FRAME.finditer(text)]
    error = EXCEPT.search(text.splitlines()[-1] if text else "")
    if not frames and not error:
        return None
    exc_type = error.group(1) if error else ""
    message = error.group(2).strip() if error else ""
    last_line, last_path = frames[-1] if frames else (0, "")
    return {"frames": frames, "type": exc_type, "message": message, "line": last_line, "path": last_path}


def hint(exc_type, message):
    base = HINTS.get(exc_type, "예외 메시지와 마지막 File 줄을 기준으로 변수와 import를 확인하세요.")
    if message:
        base += f"\n메시지: {message}"
    return base


def analyze_traceback(text, root):
    parsed = parse_traceback(text)
    if not parsed:
        return None
    rel = _relative(root, parsed["path"]) if parsed["path"] else ""
    lines = [f"오류 분석 · {parsed['type'] or '예외'}", hint(parsed["type"], parsed["message"])]
    if rel and parsed["line"]:
        lines.append(f"마지막 위치 · {rel}:{parsed['line']}")
        snippet = _read_snippet(root, rel, parsed["line"])
        if snippet:
            lines.append(snippet)
    if parsed["frames"]:
        tail = ", ".join(f"{_relative(root, path)}:{line}" for line, path in parsed["frames"][-4:])
        lines.append("호출 경로: " + tail)
    return "\n".join(lines)


def analyze_source(code, question):
    if not code.strip():
        return None
    error = syntax_error(code)
    if error or wants_analysis(question, code):
        text = diagnosis(code)
        if error:
            return f"문법 분석\n{text}"
        try:
            summary = Program(code).summary()
        except SyntaxError:
            return text
        return f"{text}\n\n코드 검토\n{summary}"
    if wants_explain(question):
        try:
            return "코드 설명\n" + Program(code).summary()
        except SyntaxError as exc:
            return diagnosis(code) + f"\n{exc.msg}"
    return None


def analyze_question(question, code, root):
    text = f"{question}\n{code}".strip()
    if TRACE.search(text):
        answer = analyze_traceback(text, root)
        if answer:
            return {"text": answer, "focus": None, "hits": []}
    if code and isinstance(code, str) and code.strip():
        answer = analyze_source(code, question)
        if answer:
            return {"text": answer, "focus": None, "hits": []}
    if wants_analysis(question) and not code.strip():
        return {"text": "에러 메시지나 Traceback 전체를 붙여 넣거나, 문제가 나는 파일을 연 뒤 다시 질문하세요.",
                "focus": None, "hits": []}
    return None


def try_quick_fix(code, question):
    if not code.strip() or not wants_analysis(question):
        return None
    if syntax_error(code):
        try:
            fixed = suggest(code, "콜론과 괄호를 고쳐줘")
        except ValueError:
            return None
        if fixed != code:
            return fixed
    return None