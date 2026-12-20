"""Local masking and review of answers pasted from Google Search."""
import io
import json
import keyword
import re
import secrets
import ast
import tokenize
from collections import OrderedDict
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
            _sessions.move_to_end(masker.session)
            while len(_sessions) > 12:
                _sessions.popitem(last=False)
        return {"query": query, "session": masker.session}

    answer = body.get("answer", "")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 100000:
        raise ValueError("가져올 답변 내용을 확인하세요.")
    with _lock:
        masker = _sessions.get(body.get("session"))
        if masker is None:
            raise ValueError("검색 세션이 종료됐습니다. 검색을 다시 준비하세요.")
        answer = masker.restore(answer)
    result = {"text": answer, "model": "Google 검색", "answer_mode": "ai"}
    if not body.get("merge"):
        return result
    path, base, old, prefix = (body.get(k) for k in ("path", "base", "old", "prefix"))
    if not all(isinstance(v, str) for v in (path, base, old, prefix)) or not old or not base.startswith(prefix + old):
        raise ValueError("선택한 코드와 원본의 범위가 일치하지 않습니다.")
    blocks = re.findall(r"(?m)^\x60\x60\x60(?:python|py)?[ \t]*\n([\s\S]*?)^\x60\x60\x60[ \t]*$", answer)
    if len(blocks) > 1:
        raise ValueError("병합할 Python 코드 블록 하나만 선택하세요.")
    replacement = (blocks[0] if blocks else answer).rstrip("\r\n")
    if old.endswith("\n"):
        replacement += "\n"
    proposal = finalize_changes(base, path, "", [(len(prefix), len(prefix) + len(old), old, replacement)])
    return dict(result, target=path, diff=proposal["diff"], merge_changes=proposal["changes"],
                merge_spans=proposal["spans"], merge_warnings=proposal["warnings"])
