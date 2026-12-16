"""Local syntax diagnostics for editor buffers and AI code blocks. Never executes code."""
import json
from pathlib import PurePosixPath

from app.edit_rules import syntax_error, LIMIT


def diagnostics(source, path):
    if not isinstance(source, str) or len(source.encode("utf-8")) > LIMIT:
        raise ValueError("문법 검사 원문은 2 MB 이하의 텍스트여야 합니다.")
    if not isinstance(path, str) or len(path) > 1000:
        raise ValueError("검사할 파일 형식을 확인하세요.")
    ext = PurePosixPath(path).suffix.lower()
    if ext not in {".py", ".pyw", ".pyi", ".json", ".ipynb"}:
        return {"supported": False, "errors": []}
    error = None
    if ext in {".py", ".pyw", ".pyi"}:
        error = syntax_error(source)
    else:
        try:
            json.loads(source)
        except json.JSONDecodeError as exc:
            error = SyntaxError(exc.msg, (path, exc.lineno, exc.colno, ""))
        except (ValueError, RecursionError) as exc:
            error = SyntaxError(str(exc))
    if error is None:
        return {"supported": True, "errors": []}
    lines = source.split("\n")
    line = min(max(error.lineno or 1, 1), len(lines))
    column = min(max(error.offset or 1, 1), len(lines[line - 1]) + 1)
    end_line = min(max(getattr(error, "end_lineno", None) or line, line), len(lines))
    end_column = min(max(getattr(error, "end_offset", None) or column + 1, 1), len(lines[end_line - 1]) + 1)
    start = sum(len(part) + 1 for part in lines[:line - 1]) + column - 1
    end = sum(len(part) + 1 for part in lines[:end_line - 1]) + end_column - 1
    if end <= start:
        end = min(len(source), start + 1)
    # At EOF, highlight the preceding character rather than an invisible range.
    if end <= start and start:
        start -= 1
    raw = str(error.msg)
    if isinstance(error, IndentationError):
        message = "들여쓰기를 확인하세요."
    elif "was never closed" in raw:
        message = "닫는 괄호가 누락되었습니다."
    elif "does not match opening parenthesis" in raw or "unmatched" in raw:
        message = "괄호 짝이 맞지 않습니다."
    elif "unterminated string" in raw or "unterminated triple-quoted" in raw:
        message = "문자열을 닫는 따옴표가 필요합니다."
    elif raw == "expected ':'":
        message = "문장 끝에 콜론(:)이 필요합니다."
    elif raw == "invalid syntax":
        message = "Python 문법을 확인하세요."
    else:
        message = "문법을 확인하세요."
    return {"supported": True, "errors": [{
        "line": line, "column": column,
        "start": len(source[:start].encode("utf-16-le")) // 2,
        "end": len(source[:end].encode("utf-16-le")) // 2,
        "message": message, "detail": raw[:240],
    }]}
