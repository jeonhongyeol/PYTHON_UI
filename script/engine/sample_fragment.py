"""Recognize incomplete pasted samples without inventing missing data."""
import json
import re

def sample_kind(text):
    text = text.lstrip("\ufeff \r\n\t")
    fence = re.match(r"(?i)^\x60\x60\x60(json|html|xml)\s*\n", text)
    if fence:
        text = text[fence.end():]
    if text.startswith(("{", "[")) or re.match(r'^"[^"\n]+"\s*:', text):
        try:
            json.loads(text)
            return "JSON", False
        except (ValueError, RecursionError):
            return "JSON", True
    if re.match(r"(?is)^<(?:/?[a-z]|!doctype|!--|\?xml)", text):
        return "HTML/XML", True
    return "", False

def split_sample(question, attachment=""):
    if attachment:
        if not isinstance(attachment, str):
            return question, "", "", False
        kind, partial = sample_kind(attachment)
        return question, attachment, kind, partial
    lines = question.splitlines(keepends=True)
    for i, line in enumerate(lines):
        kind, partial = sample_kind(line)
        if not kind:
            continue
        prefix = "".join(lines[:i]).strip()
        data = "".join(lines[i:]).strip()
        fence = re.match(r"(?i)^\x60\x60\x60(?:json|html|xml)\s*\n", data)
        if fence:
            data = data[fence.end():]
            data = re.sub(r"\n\x60\x60\x60\s*$", "", data)
        # Only split a clearly separated trailing natural-language request.
        if not prefix:
            head, sep, tail = data.rpartition("\n")
            if sep and re.match(r"^[가-힣A-Za-z]", tail.strip()) and re.search(r"파싱|추출|설명|작성|수정|변경|보여|알려|만들", tail):
                prefix, data = tail.strip(), head
        kind, partial = sample_kind(data)
        if kind:
            return prefix or f"{kind} 표본의 구조를 설명하고 파싱 방법을 알려주세요.", data, kind, partial
    # Inline JSON following a natural-language request, not arbitrary Python.
    match = re.search(r'(?:\{\s*(?:"|$)|\[\s*(?:\{|"|$))', question)
    if match and re.search(r"json|파싱|추출|컬럼|키|구조", question[:match.start()], re.I):
        prefix, data = question[:match.start()].strip(), question[match.start():].strip()
        kind, partial = sample_kind(data)
        if kind:
            return prefix, data, kind, partial
    return question, "", "", False

def observed_keys(text, limit=80):
    """Only complete quoted key tokens, without guessing nesting or values."""
    keys = []
    decoder = json.JSONDecoder()
    pos = 0
    while pos < len(text) and len(keys) < limit:
        if text[pos] != '"':
            pos += 1
            continue
        try:
            value, end = decoder.raw_decode(text, pos)
        except (ValueError, RecursionError):
            break
        if isinstance(value, str) and re.match(r"\s*:", text[end:]) and value not in keys:
            keys.append(value)
        pos = end
    return keys

def guidance(kind, partial):
    if kind == "JSON" and partial:
        return "JSON 일부 발췌 표본입니다. 닫힘 누락 또는 중간 절단 가능성이 있습니다. 전체 JSON 유효성 오류만 답하지 말고 보이는 키·중첩·배열 구조와 요청한 파싱 코드를 설명하세요. 누락된 값이나 경로는 추측하지 말고 실제 전체 응답에는 json.loads/response.json을 사용하세요. 발췌 표본의 전체 건수나 완전성을 보장하지 마세요."
    if kind == "HTML/XML":
        return "HTML/XML 화면 일부일 수 있습니다. 닫는 태그가 없어도 확인 가능한 요소·속성·테이블 구조를 분석하세요. 보이지 않는 태그나 선택자를 만들어내지 말고 전체 페이지에서 검증이 필요한 부분을 표시하세요."
    return ""
