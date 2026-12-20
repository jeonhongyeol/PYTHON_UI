"""Local masking and review of answers pasted from Google Search."""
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


TOKEN = re.compile(r"\bpn_[0-9a-f]{24}_[a-z]+_[0-9]+\b")


class CodeMasker:
    def __init__(self):
        self.session = secrets.token_hex(12)
        self.tokens = {}
        self.originals = {}
        self.terms = {}

    def token(self, kind, original):
        key = kind, original
        if key not in self.tokens:
            token = f"pn_{self.session}_{kind}_{len(self.tokens) + 1}"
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
        if source.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(source)
            except ValueError:
                pass
            else:
                return json.dumps(self.mask_json(parsed), ensure_ascii=False, indent=2)
        pairs = []
        for item in tokenize.generate_tokens(io.StringIO(source).readline):
            kind, value = item.type, item.string
            if kind == tokenize.NAME and not keyword.iskeyword(value):
                original = value
                value = self.token("name", value)
                self.terms[original] = value
            elif kind == tokenize.STRING:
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
                               tokenize.NEWLINE, tokenize.NL, tokenize.ENDMARKER}:
                raise ValueError("해석할 수 없는 코드 조각입니다. 범위를 다시 선택하세요.")
            pairs.append((kind, value))
        return tokenize.untokenize(pairs)

    def question(self, question):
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
                if "_str_" in token or "_val_" in token:
                    return original
                if "_key_" in token:
                    return json.dumps(original, ensure_ascii=False)
                return match[0][0] + original + match[0][-1]
            return original
        return re.sub(r"""(['"])(pn_[0-9a-f]{24}_[a-z]+_[0-9]+)\1|""" + TOKEN.pattern,
                      replace, answer)


_sessions = OrderedDict()
_queries = {}
_lock = Lock()


def handle(action, body):
    if action == "google-preview":
        question, code = body.get("question", ""), body.get("code", "")
        if not isinstance(question, str) or not isinstance(code, str) or len(question) + len(code) > 16000:
            raise ValueError("검색할 질문과 코드 범위를 줄이세요.")
        with _lock:
            masker = _sessions.get(body.get("session")) or CodeMasker()
            try:
                masked = masker.mask(code)
            except (SyntaxError, tokenize.TokenError) as exc:
                raise ValueError("완전한 Python 문장이 포함되도록 줄을 선택하세요.") from exc
            query = "\n\n".join(part for part in (masker.question(question), masked) if part)
            _sessions[masker.session] = masker
            _queries[masker.session] = query
            _sessions.move_to_end(masker.session)
            while len(_sessions) > 12:
                expired, _ = _sessions.popitem(last=False)
                _queries.pop(expired, None)
        return {"query": query, "session": masker.session}

    with _lock:
        masker = _sessions.get(body.get("session"))
        if masker is None:
            raise ValueError("검색 세션이 종료됐습니다. 검색을 다시 준비하세요.")
        query = _queries[masker.session]
        if body.get("query") != query:
            raise ValueError("검색 미리보기가 변경됐습니다. 다시 확인하세요.")
        originals = masker.originals.copy()
    import subprocess
    import sys
    from pathlib import Path
    try:
        process = subprocess.run([sys.executable, "-X", "utf8", "-m", "engine.google_search"],
                                 cwd=Path(__file__).resolve().parents[1], input=json.dumps(query),
                                 encoding="utf-8", capture_output=True, timeout=20, check=True)
        found = json.loads(process.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Google 검색 프로세스가 실패했습니다.") from exc
    if found.get("error"):
        raise ValueError(found["error"])
    snapshot = CodeMasker()
    snapshot.originals = originals
    overview = snapshot.restore(found["overview"])
    answer = overview or "AI 개요가 HTTP 응답에 없어 검색 결과만 표시합니다.\n\n" + snapshot.restore(found["results"])
    result = {"text": answer, "model": "Google 검색", "answer_mode": "ai"}
    if not body.get("merge") or not overview:
        return result
    path, base, old, prefix = (body.get(k) for k in ("path", "base", "old", "prefix"))
    if not all(isinstance(v, str) for v in (path, base, old, prefix)) or not old or not base.startswith(prefix + old):
        raise ValueError("선택한 코드와 원본의 범위가 일치하지 않습니다.")
    blocks = re.findall(r"(?m)^\x60\x60\x60(?:python|py)?[ \t]*\n([\s\S]*?)^\x60\x60\x60[ \t]*$", answer)
    if len(blocks) != 1:
        result["text"] += "\n\n병합 보류 · 교체 코드 블록 하나를 확인해야 합니다."
        return result
    replacement = blocks[0].rstrip("\r\n")
    if old.endswith("\n"):
        replacement += "\n"
    try:
        proposal = finalize_changes(base, path, "", [(len(prefix), len(prefix) + len(old), old, replacement)])
    except ValueError as exc:
        result["text"] += "\n\n병합 보류 · " + str(exc)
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
            return None

    url = "https://www.google.com/search?" + urlencode({"q": query, "hl": "ko"})
    if not query.strip() or len(url) > 8000:
        raise ValueError("검색어가 비어 있거나 너무 깁니다. 코드 범위를 줄이세요.")
    try:
        with build_opener(NoRedirect).open(Request(url, headers={"Accept": "text/html"}), timeout=12) as response:
            raw = response.read(2_000_001)
            encoding = response.headers.get_content_charset() or "utf-8"
    except HTTPError as exc:
        raise ValueError(f"Google 검색 결과를 받지 못했습니다 (HTTP {exc.code}).") from None
    except (URLError, OSError):
        raise ValueError("Google 검색에 연결하지 못했거나 응답 시간이 초과됐습니다.") from None
    if len(raw) > 2_000_000:
        raise ValueError("Google 검색 응답 크기가 제한을 초과했습니다.")
    html = raw.decode(encoding, errors="replace")
    parser = GoogleResultParser()
    parser.feed(html)
    parser.close()
    result = parser.result()
    if not any(result.values()):
        raise ValueError("응답 HTML에 읽을 수 있는 검색 결과가 없습니다. AI 개요가 동적으로 로드될 수 있습니다.")
    return result


if __name__ == "__main__":
    import sys
    try:
        print(json.dumps(fetch_google(json.load(sys.stdin))))
    except (ValueError, LookupError) as exc:
        print(json.dumps({"error": str(exc)}))
