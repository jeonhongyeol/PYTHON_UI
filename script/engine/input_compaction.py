"""Conservative formatting-only compression for read-only data samples.

Never apply to editable source, Python, natural-language requests, or generated code.
The original remains available to the caller; no reconstruction by the model.
"""
import re
from html.parser import HTMLParser

JSON_SPACE = " \t\r\n"
PUNCT = "{}[],:"

def compact_json(text):
    out = []
    quoted = escaped = False
    i = 0
    while i < len(text):
        c = text[i]
        if quoted:
            out.append(c)
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                quoted = False
            i += 1
        elif c == '"':
            out.append(c)
            quoted = True
            i += 1
        elif c in JSON_SPACE:
            start = i
            while i < len(text) and text[i] in JSON_SPACE:
                i += 1
            left = text[start-1] if start else ""
            right = text[i] if i < len(text) else ""
            # Preserve separators between literal/number tokens in malformed input.
            if left and right and left not in PUNCT and right not in PUNCT:
                out.append(text[start:i])
        else:
            out.append(c)
            i += 1
    return "".join(out)

# Strict start-tag grammar. Keep all attribute names, order and values.
# A whitespace run is replaced only outside quoted values.
TAG = re.compile(r"""<[A-Za-z][\w:-]*(?:[ \t\r\n]+[^\s"'<>/=\x60]+(?:[ \t\r\n]*=[ \t\r\n]*(?:"[^"]*"|'[^']*'|[^\s"'<> =\x60]+))?)*[ \t\r\n]*/?>\Z""")
TAG_SPACE = re.compile(r"""("[^"]*"|'[^']*')|[ \t\r\n]+""")
SENSITIVE = re.compile(r"<\s*(?:script|style|pre|textarea|title|xmp|plaintext|listing|iframe|noembed|noframes|noscript|svg|math|template)\b", re.I)

class Tags(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = [0] + [m.end() for m in re.finditer("\n", text)]
        self.edits = []

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text()
        if not raw or not TAG.fullmatch(raw):
            return
        line, col = self.getpos()
        start = self.offsets[line-1] + col
        if self.text[start:start+len(raw)] != raw:
            return
        new = TAG_SPACE.sub(lambda m: m[0] if m[1] else " ", raw)
        if raw != new:
            self.edits.append((start, start+len(raw), new))

    handle_startendtag = handle_starttag

def compact_html(text):
    # Be deliberately conservative with raw text, XML and foreign content.
    if SENSITIVE.search(text) or re.search(r"<\?xml\b|xmlns\s*=", text, re.I):
        return text
    parser = Tags(text)
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, AssertionError, RecursionError):
        return text
    result = text
    for lo, hi, new in reversed(parser.edits):
        result = result[:lo] + new + result[hi:]
    return result

def compact_sample(text):
    if not isinstance(text, str) or not text:
        return text
    start = text.lstrip(" \t\r\n")
    if start.startswith(("{", "[")):
        return compact_json(text)
    if re.match(r"(?i)^<(?:!doctype\b|[a-z][\w:-]*(?=[\s/>]))", start):
        return compact_html(text)
    return text
