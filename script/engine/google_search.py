"""Local masking and review of Google AI Mode answers."""
import io
import json
import keyword
import re
import secrets
import ast
import tokenize
from collections import OrderedDict
from html.parser import HTMLParser
from threading import Lock

from engine.file_merge import finalize_changes


TOKEN = re.compile(r"(?<![A-Za-z0-9_])ZX[A-Z]{4}(?![A-Za-z0-9_])")
PUBLIC = {
    "requests", "pandas", "numpy", "BeautifulSoup", "selenium", "webdriver",
    "read_csv", "read_excel", "to_csv", "json", "csv", "Path", "datetime",
    "get", "post", "timeout",
}
SECRET = re.compile(
    r"https?://[^\s'\"<>]+|[A-Za-z]:\\[^\s'\"<>]+|(?<![\w.])/(?:home|Users|das|var|opt|tmp)/[^\s'\"<>]+|"
    r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|(?i:bearer\s+\S+|authorization\s*[:=]\s*\S+|cookie\s*[:=]\s*\S+)|"
    r"\"[^\"]{2,}\"|'[^']{2,}'|(?i:\b(?:from|join|into|update|table)\s+[A-Za-z_][\w.]*)|"
    r"\b\d{8,}\b|\b[A-Fa-f0-9]{32,}\b"
)
_BLOCKED = ""
_answer_blocked = ""
last_fetch = {}


class CodeMasker:
    def __init__(self):
        self.session = secrets.token_hex(12)
        self.tokens = {}
        self.originals = {}
        self.terms = {}
        self.kinds = {}
        self.reserved = set()

    def token(self, kind, original):
        key = kind, original
        if key not in self.tokens:
            while True:
                token = "ZX" + "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(4))
                if token not in self.originals and token not in self.reserved and token != original:
                    break
            self.kinds[token] = kind
            self.tokens[key] = token
            self.originals[token] = original
        return self.tokens[key]

    def mask_json(self, value):
        if isinstance(value, dict):
            return {self.token("key", k): self.mask_json(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.mask_json(item) for item in value]
        if value is None or isinstance(value, bool):
            return value
        token = self.token("val", json.dumps(value, ensure_ascii=False))
        if isinstance(value, str) and value:
            self.terms[value] = token
        return token

    def mask(self, source):
        if not source.strip():
            return ""
        defined = set(re.findall(r"(?:^|\n)\s*(?:def|class)\s+([A-Za-z_]\w*)", source))
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
        previous = ""
        for index, item in enumerate(tokens):
            if item.type != tokenize.NAME:
                if item.type not in {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT}:
                    previous = item.string
                continue
            look = index + 1
            while look < len(tokens) and tokens[look].type in {tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT}:
                look += 1
            if look < len(tokens) and tokens[look].string == "=" and previous not in {"(", ","}:
                defined.add(item.string)
            previous = item.string
        if source.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(source)
            except ValueError:
                pass
            else:
                return json.dumps(self.mask_json(parsed), ensure_ascii=False, indent=2)
        pairs = []
        conversion = False
        for item in tokenize.generate_tokens(io.StringIO(source).readline):
            kind, value = item.type, item.string
            if kind == tokenize.OP and value == "!":
                conversion = True
                pairs.append((kind, value))
                continue
            elif kind == tokenize.NAME and conversion and value in {"r", "s", "a"}:
                conversion = False
            else:
                conversion = False
            if kind == tokenize.NAME and not keyword.iskeyword(value):
                original = value
                if original in PUBLIC and original not in defined:
                    value = original
                else:
                    value = self.token("name", value)
                    self.terms[original] = value
            elif kind in {getattr(tokenize, "FSTRING_START", -1), getattr(tokenize, "FSTRING_END", -2)}:
                conversion = False
            elif kind == getattr(tokenize, "FSTRING_MIDDLE", -3):
                conversion = False
                if value:
                    original = value
                    value = self.token("str", original)
                    self.terms[original] = value
            elif kind == tokenize.STRING:
                conversion = False
                token = self.token("str", value)
                try:
                    literal = ast.literal_eval(value)
                except (SyntaxError, ValueError):
                    literal = None
                if isinstance(literal, str) and literal:
                    self.terms[literal] = token
                value = repr(token)
            elif kind == tokenize.NUMBER:
                value = self.token("num", value)
                kind = tokenize.NAME
            elif kind == tokenize.COMMENT:
                value = "# [주석 제거됨]"
            elif kind not in {tokenize.NAME, tokenize.OP, tokenize.INDENT, tokenize.DEDENT,
                               tokenize.NEWLINE, tokenize.NL, tokenize.ENDMARKER,
                               getattr(tokenize, "FSTRING_START", -1), getattr(tokenize, "FSTRING_END", -2),
                               getattr(tokenize, "FSTRING_MIDDLE", -3)}:
                raise ValueError("해석할 수 없는 코드 조각입니다. 범위를 다시 선택하세요.")
            pairs.append((kind, value))
        return tokenize.untokenize(pairs)

    def hide_secrets(self, question):
        def hide(match):
            token = self.token("str", match.group(0))
            self.terms[match.group(0)] = token
            return token
        return SECRET.sub(hide, question)

    def question(self, question):
        # Retain public HTTP diagnostics while anonymizing private JSON fields.
        public = {"statusCode", "status", "message", "error", "code", "detail"}
        from http import HTTPStatus
        phrases = {item.phrase.lower() for item in HTTPStatus}

        def field(match):
            raw = match[0]
            if raw.startswith('"'):
                value = json.loads(raw)
                if value in public or value.lower() in phrases:
                    return raw
            return json.dumps(self.token("val", raw))

        def protect(part):
            if not part[0].startswith("{"):
                return self.hide_secrets(part[0])
            try:
                json.loads(part[0])
            except ValueError:
                return self.hide_secrets(part[0])
            return re.sub(r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?',
                          lambda m: m[0] if re.fullmatch("[45][0-9]{2}", m[0]) else field(m), part[0])

        question = re.sub(r'\{[^{}]*\}|[^{}]+|[{}]', protect, question)
        def short_name(match):
            name = match[0]
            if name in {"HTTP","HTTPS","JSON","HTML","POST","UTF","SQL","API","CSV","XML","GET","URL","DATA","ERROR"} or name in self.originals:
                return name
            return self.terms.get(name) or self.token("name", name)
        question = re.sub(r"(?<![A-Za-z0-9_])[A-Z][A-Z_0-9]{3,}(?![A-Za-z0-9_])", short_name, question)
        terms = {k: v for (kind, k), v in self.tokens.items() if kind in {"name", "key"}}
        terms.update(self.terms)
        if not terms:
            return question
        pattern = r"(?<![A-Za-z0-9_])(?:" + "|".join(
            re.escape(term) for term in sorted(terms, key=len, reverse=True)
        ) + r")(?![A-Za-z0-9_])"
        return re.sub(pattern, lambda match: terms[match[0]], question)

    def restore(self, answer):
        def replace(match):
            token = TOKEN.search(match[0])[0]
            if token not in self.originals:
                raise ValueError("현재 질문에 없는 마스킹 토큰이 있습니다.")
            original = self.originals[token]
            if match[0] != token:
                if self.kinds[token] in ("str", "val"):
                    return original
                if self.kinds[token] == "key":
                    return json.dumps(original, ensure_ascii=False)
                return match[0][0] + original + match[0][-1]
            return original
        return re.sub(r"""(['"])(ZX[A-Z]{4})\1|""" + TOKEN.pattern,
                      replace, answer)


_sessions = OrderedDict()
_queries = {}
_bound = {}
_lock = Lock()


def _hold(path, prefix, old, reason):
    where = ""
    if isinstance(path, str) and path and isinstance(prefix, str) and isinstance(old, str) and old:
        start = prefix.count("\n") + 1
        end = start + old.count("\n") - (1 if old.endswith("\n") else 0)
        if end < start:
            end = start
        where = f" · {path} {start}~{end}행"
    elif isinstance(path, str) and path:
        where = f" · {path}"
    return f"\n\n자동 병합 보류{where}\n{reason}\n수정 코드 보기 / 코드 복사 / 원본 위치 이동"


def _leftover(text):
    return bool(re.search(r"\bpn_[0-9a-fA-F_]*", text or ""))


def _suspicious(old, new):
    markers = ("subprocess", "os.system", "eval(", "exec(", "socket.", "__import__")
    if any(marker in new and marker not in old for marker in markers):
        return True
    old_urls = set(re.findall(r"https?://[^\s'\"\\)]+", old))
    new_urls = set(re.findall(r"https?://[^\s'\"\\)]+", new))
    return bool(new_urls - old_urls)


_jobs = {}
_STAGES = {
    "blocked": "Google 비정상 트래픽 감지 · 검색 중단",
    "challenge": "Google 확인 화면 · 이미지를 직접 맞춘 뒤 검색을 이어갑니다",
    "chrome": "Chrome 시작 중 · 질문 전송 전",
    "inspect": "검색 중단 · Chrome 화면 확인 중 (최대 30초, 창을 닫으면 종료)",
    "opening": "Google 접속 중 · 질문 전송 전",
    "tab": "검색창 입력 완료 · AI 모드 버튼 확인 중",
    "direct": "AI 모드 페이지 여는 중 · 질문 전송 전",
    "flow": "Google 검색 요청 경로 및 응답 확인 중",
    "input": "Google 검색창에 마스킹한 질문 입력 중",
    "submit": "AI 모드 클릭 중",
    "waiting": "AI 모드 클릭 완료 · 답변 확인 중",
    "received": "답변 수신 · Chrome 종료 및 이름 복원 준비",
}


def _stage(folder):
    stages = [(path.stat().st_mtime_ns, _STAGES[path.name]) for path in folder.iterdir() if path.name in _STAGES]
    if stages:
        return max(stages, key=lambda item: item[0])[1]
    return "검색 프로세스 시작 중 · 질문 전송 전"


def handle(action, body):
    if action == "google-status":
        with _lock:
            folder = _jobs.get(body.get("session"))
            return {"stage": _stage(folder) if folder else ""}
    if action == "google-preview":
        question, code = body.get("question", ""), body.get("code", "")
        if not isinstance(question, str) or not isinstance(code, str) or len(question) + len(code) > 16000:
            raise ValueError("검색할 질문과 코드 범위를 줄이세요.")
        with _lock:
            session = body.get("session")
            if session and session in _sessions and _bound.get(session) == code:
                masker = _sessions[session]
            else:
                masker = CodeMasker()
            try:
                masker.reserved.update(TOKEN.findall(question + " " + code))
                masked = masker.mask(code)
            except (SyntaxError, tokenize.TokenError, ValueError) as exc:
                raise ValueError("완전한 Python 문장이 포함되도록 줄을 선택하세요.") from exc
            from engine.request_date import CALENDAR, calendar_hint
            calendar = calendar_hint(question).strip() if CALENDAR.search(question) else ""
            query = "\n\n".join(part for part in (calendar, masker.question(question), masked) if part)
            from urllib.parse import urlencode
            if len("https://www.google.com/search?" + urlencode({"q": query, "hl": "ko"})) > 8000:
                raise ValueError("검색 주소가 너무 깁니다. 원문을 자르지 않고 중단했습니다.")
            _sessions[masker.session] = masker
            _queries[masker.session] = query
            _bound[masker.session] = code
            _sessions.move_to_end(masker.session)
            while len(_sessions) > 12:
                expired, _ = _sessions.popitem(last=False)
                _queries.pop(expired, None)
                _bound.pop(expired, None)
        return {
            "query": query,
            "session": masker.session,
            "warning": "코드 구조와 공개 기술 이름은 검색어에 남을 수 있습니다. 전송 전에 미리보기를 확인하세요.",
        }

    with _lock:
        if _answer_blocked:
            raise ValueError(_answer_blocked)
        masker = _sessions.get(body.get("session"))
        if masker is None:
            raise ValueError("검색 세션이 종료됐습니다. 검색을 다시 준비하세요.")
        query = _queries[masker.session]
        if body.get("query") != query:
            raise ValueError("검색 미리보기가 변경됐습니다. 다시 확인하세요.")
        originals = masker.originals.copy()
        kinds = masker.kinds.copy()
    import subprocess
    import sys
    from pathlib import Path
    from tempfile import TemporaryDirectory
    session = body["session"]
    with TemporaryDirectory(prefix="pynote-search-") as folder:
        with _lock:
            if _answer_blocked:
                raise ValueError(_answer_blocked)
            if _jobs:
                raise ValueError("다른 Google 검색이 진행 중입니다. 중복 전송을 취소했습니다.")
            _jobs[session] = Path(folder)
        try:
            process = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "engine.google_ai_browser", folder],
                cwd=Path(__file__).resolve().parents[1], input=json.dumps(query),
                encoding="utf-8", capture_output=True, timeout=300, check=True,
            )
            found = json.loads(process.stdout)
            if found.get("error") and any(word in found["error"] for word in ("거절", "한도", "접근 제한", "자동 요청")):
                with _lock:
                    globals()["_answer_blocked"] = found["error"] + " 이번 실행에서는 Google 검색을 중단합니다. 로컬 경량 AI를 선택하세요."
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"{_stage(Path(folder))} · 300초 시간 초과") from exc
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ValueError(f"{_stage(Path(folder))} · Google 검색 프로세스 실패") from exc
        finally:
            with _lock:
                stage = _stage(_jobs.pop(session))
    if found.get("error"):
        message = found["error"]
        if _answer_blocked:
            message = _answer_blocked
        raise ValueError(f"{stage} · {message}")
    snapshot = CodeMasker()
    snapshot.originals = originals
    snapshot.kinds = kinds
    try:
        overview = snapshot.restore(found.get("overview") or "")
        results = snapshot.restore(found.get("results") or "")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if _leftover(overview) or _leftover(results):
        raise ValueError("복원하지 못한 마스킹 토큰이 있어 답변을 표시하지 않았습니다.")
    if overview:
        answer = ("Google AI 모드" if found.get("provider") else "Google AI 개요") + "\n\n" + overview
    elif results:
        answer = "Google 일반 검색 결과\n\n" + results
    else:
        raise ValueError("유효한 답변을 확인하지 못했습니다.")
    result = {"text": answer, "model": found.get("provider", "Google 검색"), "answer_mode": "ai" if overview else "search"}
    if not body.get("merge") or not overview:
        if body.get("merge") and not overview:
            result["text"] += _hold(body.get("path"), body.get("prefix"), body.get("old"),
                                    "AI 개요가 아니어서 선택 줄에 적용하지 않습니다.")
        return result
    path, base, old, prefix = (body.get(k) for k in ("path", "base", "old", "prefix"))
    if not all(isinstance(v, str) for v in (path, base, old, prefix)) or not old or not base.startswith(prefix + old):
        raise ValueError("선택한 코드와 원본의 범위가 일치하지 않습니다.")
    if answer.count("```") % 2:
        result["text"] += _hold(path, prefix, old, "답변이 중간에 끊겨 교체 범위를 확정할 수 없습니다.")
        return result
    blocks = re.findall(r"(?m)^\x60\x60\x60(?:python|py)?[ \t]*\n([\s\S]*?)^\x60\x60\x60[ \t]*$", answer)
    if len(blocks) != 1:
        reason = ("교체할 코드 블록이 두 개여서 적용 범위를 확정할 수 없습니다."
                  if len(blocks) == 2 else "교체 코드 블록 하나를 확인해야 합니다.")
        result["text"] += _hold(path, prefix, old, reason)
        return result
    replacement = blocks[0].rstrip("\r\n")
    if "..." in replacement or "# ..." in replacement:
        result["text"] += _hold(path, prefix, old, "생략 표시가 있어 코드를 적용하지 않습니다.")
        return result
    if replacement.strip() == old.strip():
        result["text"] += _hold(path, prefix, old, "원문과 같은 코드라 변경 없음으로 처리합니다.")
        return result
    if _leftover(replacement):
        result["text"] += _hold(path, prefix, old, "복원하지 못한 토큰이 있어 병합하지 않습니다.")
        return result
    if old.endswith("\n"):
        replacement += "\n"
    restored_old = old
    if _suspicious(restored_old, replacement):
        result["text"] += _hold(path, prefix, old, "외부 전송이나 명령 실행이 새로 보여 병합을 보류합니다.")
        return result
    try:
        proposal = finalize_changes(base, path, "", [(len(prefix), len(prefix) + len(old), old, replacement)])
    except ValueError as exc:
        result["text"] += _hold(path, prefix, old, str(exc))
        return result
    if not proposal["diff"]:
        result["text"] += _hold(path, prefix, old, "원문과 같은 코드라 변경 없음으로 처리합니다.")
        return result
    return dict(result, target=path, diff=proposal["diff"], merge_changes=proposal["changes"],
                merge_spans=proposal["spans"], merge_warnings=proposal["warnings"])


class GoogleResultParser(HTMLParser):
    """Extract known visible result regions and preserve preformatted code."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.parts = {"overview": [], "results": []}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set(attrs.get("class", "").split())
        parent = self.stack[-1][1] if self.stack else ""
        region = parent
        if parent == "ignore" or tag in {"script", "style", "noscript", "svg", "nav", "header", "footer", "template"} or "hidden" in attrs or attrs.get("aria-hidden") == "true":
            region = "ignore"
        elif classes & {"m-x-content"} or attrs.get("aria-label") in {"AI Overview", "AI 개요"}:
            region = "overview"
        elif not parent and (tag == "h3" or classes & {"VwiC3b", "BNeawe", "IsZvec"}):
            region = "results"
        if region in self.parts:
            if tag == "pre":
                self.parts[region].append("\n```\n")
            elif tag in {"div", "p", "br", "li", "h3"}:
                self.parts[region].append("\n")
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, region))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                region = self.stack[i][1]
                if region in self.parts:
                    if tag == "pre":
                        self.parts[region].append("\n```\n")
                    elif tag in {"div", "p", "li", "h3"}:
                        self.parts[region].append("\n")
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.stack and self.stack[-1][1] in self.parts:
            self.parts[self.stack[-1][1]].append(data)

    def result(self):
        return {key: "".join(chunks).strip()[:24000] for key, chunks in self.parts.items()}


def fetch_google(query):
    from urllib.error import HTTPError, URLError
    from urllib.parse import urlencode
    from urllib.request import HTTPRedirectHandler, Request, build_opener

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("Google 검색이 다른 주소로 이동해 따라가지 않았습니다.")

    global _BLOCKED
    if _BLOCKED:
        raise ValueError(_BLOCKED)
    url = "https://www.google.com/search?" + urlencode({"q": query, "hl": "ko"})
    last_fetch.clear()
    last_fetch["url_host"] = "www.google.com"
    if not query.strip() or len(url) > 8000:
        raise ValueError("검색어가 비어 있거나 검색 주소가 너무 깁니다. 원문을 자르지 않고 중단했습니다.")
    from urllib.request import ProxyHandler
    try:
        with build_opener(ProxyHandler({}), NoRedirect).open(Request(url, headers={"Accept": "text/html"}), timeout=12) as response:
            raw = response.read(2_000_001)
            encoding = response.headers.get_content_charset() or "utf-8"
            status = getattr(response, "status", 200)
            last_fetch["status"] = status
            last_fetch["bytes"] = None
    except HTTPError as exc:
        if exc.code in {403, 429}:
            _BLOCKED = "Google이 요청을 거절했거나 한도를 알렸습니다. 다시 요청하지 않습니다."
            raise ValueError(_BLOCKED) from None
        raise ValueError(f"Google 검색 결과를 받지 못했습니다 (HTTP {exc.code}).") from None
    except ValueError:
        raise
    except (URLError, OSError) as exc:
        reason = str(getattr(exc, "reason", exc))
        if "CERTIFICATE" in reason.upper() or "SSL" in reason.upper():
            raise ValueError("Google 인증서를 확인하지 못했습니다.") from None
        raise ValueError("Google 검색에 연결하지 못했거나 응답 시간이 초과됐습니다.") from None
    last_fetch["bytes"] = len(raw)
    last_fetch["charset"] = encoding
    if len(raw) > 2_000_000:
        raise ValueError("Google 검색 응답 크기가 제한을 초과했습니다.")
    html = raw.decode(encoding, errors="replace")
    lowered = html[:8000].lower()
    if status in {403, 429} or "captcha" in lowered or "unusual traffic" in lowered:
        _BLOCKED = "Google이 자동 요청 확인이나 접근 제한을 보여 검색을 멈췄습니다."
        raise ValueError(_BLOCKED)
    if "enablejs" in lowered or "/httpservice/retry/enablejs" in lowered:
        raise ValueError("Google이 스크립트 실행을 요구해 답변을 읽지 못했습니다.")
    if "consent.google" in lowered or "계속하기 전에" in html:
        raise ValueError("Google 동의 화면이 나와 답변을 읽지 못했습니다.")
    if not html.strip():
        raise ValueError("Google 응답 본문이 비어 있습니다.")
    parser = GoogleResultParser()
    parser.feed(html)
    parser.close()
    result = parser.result()
    if not any(result.values()):
        raise ValueError("응답 HTML에 읽을 수 있는 검색 결과가 없습니다. AI 개요가 동적으로 로드될 수 있습니다.")
    return result


if __name__ == "__main__":
    import os
    import sys
    for key in tuple(os.environ):
        if key.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}:
            os.environ.pop(key, None)
    os.environ["no_proxy"] = "*"
    try:
        print(json.dumps(fetch_google(json.load(sys.stdin))))
    except (ValueError, LookupError) as exc:
        print(json.dumps({"error": str(exc)}))
