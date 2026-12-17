"""로컬 Python 소스 편집기. 구문만 분석하며 사용자 코드를 실행하지 않는다."""

import ast
import io
import keyword
import re
import tokenize

from app.crawl_review import Program

from app.source_parse import check_source, parse_source

EXAMPLES = (
    "빠진 콜론과 괄호를 고쳐줘",
    "변수명 data를 sales로 바꿔줘",
    "CSV 인코딩을 utf-8-sig로 변경해줘",
    "CSV 인덱스 빼줘",
    "CSV 인덱스 포함해줘",
    "API 타임아웃 15초로 변경",
    "응답 상태 검사 추가",
    "인증서 검증 켜기",
    "셀레늄 대기 20초로 변경",
    "선택자 '#old'를 '#new'로 변경",
    "내 코드에서 click_element 어디서 호출해?",
    "기존 코드처럼 #show 클릭 추가",
    "프로젝트 기준으로 메서드 오타 수정",
    "기존 코드처럼 API 타임아웃 맞춰줘",
)
LIMIT = 2_000_000
FILTER = "Python 파일 (*.py)"


def syntax_error(source):
    try:
        # ast.parse만으로는 함수 밖의 return 같은 오류를 잡을 수 없다.
        check_source(source)
    except SyntaxError as exc:
        return exc
    except (ValueError, RecursionError, OverflowError) as exc:
        return SyntaxError(str(exc))
    return None


def diagnosis(source):
    if not source.strip():
        return "검사할 Python 코드를 입력하세요."
    error = syntax_error(source)
    if not error:
        return "문법 검사 통과 · 실행 결과는 검사하지 않습니다."
    msg = error.msg
    if msg == "expected ':'":
        msg = "문장 끝에 콜론(:)이 필요합니다."
    elif "was never closed" in msg:
        msg = f"{msg[1]} 괄호를 닫아 주세요."
    elif isinstance(error, IndentationError):
        msg = "들여쓰기를 확인하세요."
    elif "unterminated string" in msg:
        msg = "문자열을 닫는 따옴표가 필요합니다."
    elif msg == "invalid syntax":
        msg = "문법이 올바르지 않습니다."
    return f"문법 오류 · {error.lineno or 1}행 {error.offset or 1}열 · {msg}"


def tokens(source):
    return tokenize.generate_tokens(io.StringIO(source).readline)


def repair(source, colon, bracket):
    for _ in range(32):
        error = syntax_error(source)
        if not error or not error.lineno:
            break
        if colon and error.msg == "expected ':'":
            suffix = ":"
        elif bracket and "was never closed" in error.msg:
            suffix = {"(": ")", "[": "]", "{": "}"}.get(error.msg[1])
            if not suffix:
                break
        else:
            break
        # 문자열 안의 #은 보존하고, 실제 주석과 공백 앞에 삽입한다.
        lines = source.split("\n")
        row = error.lineno - 1
        if suffix != ":":
            indent = len(lines[row]) - len(lines[row].lstrip())
            for i in range(row + 1, len(lines)):
                line = lines[i]
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                if len(line) - len(line.lstrip()) <= indent:
                    break
                row = i
        end = len(lines[row])
        try:
            for tok in tokens(source):
                if tok.start[0] > row + 1:
                    break
                if tok.start[0] == row + 1 and tok.type == tokenize.COMMENT:
                    end = tok.start[1]
                    break
        except (tokenize.TokenError, IndentationError):
            pass
        end = len(lines[row][:end].rstrip())
        lines[row] = lines[row][:end] + suffix + lines[row][end:]
        source = "\n".join(lines)
    return source


def rename(source, old, new):
    if not all(s.isidentifier() and not keyword.iskeyword(s) for s in (old, new)):
        raise ValueError("변수명에는 예약어가 아닌 Python 식별자를 사용하세요.")
    lines = source.split("\n")
    edits = []
    previous = None
    for tok in tokens(source):
        if tok.type == tokenize.NAME and previous != ".":
            if tok.string == new and old != new:
                raise ValueError(f"이미 사용 중인 이름입니다: {new}")
            if tok.string == old:
                edits.append(tok)
        if tok.type not in (tokenize.NL, tokenize.COMMENT):
            previous = tok.string
    for tok in reversed(edits):
        row, col = tok.start
        line = lines[row - 1]
        lines[row - 1] = line[:col] + new + line[tok.end[1]:]
    return "\n".join(lines)


def change_csv(source, options):
    # AST 열 번호는 문자 수가 아닌 UTF-8 바이트 수다.
    data = source.encode()
    starts = [0] + [m.end() for m in re.finditer(b"\n", data)]
    edits = []
    for call in ast.walk(parse_source(source)):
        if not isinstance(call, ast.Call):
            continue
        name = getattr(call.func, "attr", getattr(call.func, "id", None))
        if name not in ("read_csv", "to_csv"):
            continue
        missing = options.copy()
        if name == "read_csv":
            missing.pop("index", None)
        for arg in call.keywords:
            if arg.arg in missing:
                value = arg.value
                edits.append((starts[value.lineno - 1] + value.col_offset,
                              starts[value.end_lineno - 1] + value.end_col_offset,
                              missing.pop(arg.arg)))
        if missing:
            if any(arg.arg is None for arg in call.keywords):
                raise ValueError("**옵션이 있는 CSV 호출은 중복 인자를 확인한 뒤 직접 수정하세요.")
            pos = starts[call.end_lineno - 1] + call.end_col_offset - 1
            args = [*call.args, *call.keywords]
            if args:
                last = max(args, key=lambda a: (a.end_lineno, a.end_col_offset))
                pos = starts[last.end_lineno - 1] + last.end_col_offset
            text = ", ".join(f"{k}={v}" for k, v in missing.items())
            edits.append((pos, pos, (", " if args else "") + text))
    for start, end, text in sorted(edits, reverse=True):
        data = data[:start] + text.encode() + data[end:]
    return data.decode()


def suggest(source, request):
    """요청 하나를 적용한 후보를 반환한다. 적용 여부는 사용자가 결정한다."""
    q = re.sub(r"""['"`]""", "", request.strip())
    if not source.strip():
        raise ValueError("먼저 편집할 코드를 입력하세요.")
    if re.search("문법|콜론|괄호|구문", q):
        result = repair(source, "콜론" in q or "괄호" not in q,
                        "괄호" in q or "콜론" not in q)
    elif syntax_error(source):
        raise ValueError("문법 오류부터 고쳐 주세요.")
    elif re.search("타임아웃|timeout|대기|상태\\s*(검사|코드)|raise_for_status|인증서|선택자", q, re.I):
        result = Program(source).modify(request)
    elif "변수" in q or re.fullmatch(r"\w+[을를]\s+\w+로\s*(?:바꿔|변경).*", q) and not re.search("csv|인덱스|인코딩", q, re.I):
        names = re.sub(r"변수(?:명| *이름)?[을를]?", "", q).strip()
        match = re.fullmatch(r"(\w+?)(?:[을를]\s+|\s*(?:→|->)\s*|\s+)"
                             r"(\w+?)(?:(?:으로|로)\s*(?:바|변|수정).*|(?:으로|로)?)", names)
        if not match:
            raise ValueError(EXAMPLES[1] + " 형식으로 입력하세요.")
        result = rename(source, *match.groups())
    elif re.search("csv|인코딩|인덱스|index", q, re.I):
        options = {}
        encodings = re.findall(r"utf[-_ ]?8(?:[-_ ]?sig)?|cp949|euc[-_ ]?kr", q, re.I)
        if encodings:
            key = re.sub("[-_ ]", "", encodings[-1].lower())
            options["encoding"] = repr({"utf8": "utf-8", "utf8sig": "utf-8-sig",
                                        "cp949": "cp949", "euckr": "euc-kr"}[key])
        elif "인코딩" in q:
            raise ValueError("utf-8, utf-8-sig, cp949, euc-kr 중 하나를 지정하세요.")
        if re.search("인덱스|index", q, re.I):
            if re.search("제외|빼|삭제|제거|없이|끄|꺼|false|않|안 |말", q, re.I):
                options["index"] = "False"
            elif re.search("포함|추가|넣|켜|true|저장", q, re.I):
                options["index"] = "True"
            else:
                raise ValueError("CSV 인덱스를 포함할지 제외할지 지정하세요.")
        result = change_csv(source, options)
    else:
        raise ValueError("지원하지 않는 요청입니다. 사용 예시에서 수정 방법을 선택하세요.")
    if result == source:
        raise ValueError("변경할 곳이 없습니다. 코드와 요청을 확인하세요.")
    return result


def source_encoding(data):
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    if encoding not in ("utf-8", "utf-8-sig", "cp949", "euc-kr", "euc_kr", "ascii"):
        raise ValueError("UTF-8 또는 CP949, EUC-KR로 저장한 Python 파일을 사용하세요.")
    return encoding
