"""Recover source spelling after browser newline normalization and AI rewrites."""

import ast
import difflib
import io
import re
import tokenize
from collections import Counter


def lf(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def restore_endings(original, edited):
    """The editor owns line contents, including explicitly typed whitespace."""
    old = lf(original)
    new = lf(edited)
    if old == new:
        return original
    if "\r" not in original:
        return new
    endings = re.findall(r"\r\n?|\n", original)
    if len(set(endings)) == 1:
        return new.replace("\n", endings[0])
    before, after = old.split("\n"), new.split("\n")
    mapped = [""] * (len(after) - 1)

    def ending(i):
        return endings[min(max(0, i), len(endings) - 1)]

    if (
        len(before) == len(after)
        and sum(a != b for a, b in zip(before, after, strict=True)) <= 1
    ):
        mapped = endings
    else:
        for tag, a, b, c, d in difflib.SequenceMatcher(
            None, before, after
        ).get_opcodes():
            for j in range(c, min(d, len(mapped))):
                if tag == "insert" or j - c >= b - a:
                    mapped[j] = ending(b - 1 if b else 0)
                else:
                    mapped[j] = ending(a + j - c)
    return (
        "".join(line + sep for line, sep in zip(after[:-1], mapped, strict=True))
        + after[-1]
    )


def _tokens(source):
    offsets = [0]
    offsets.extend(m.end() for m in re.finditer("\n", source))
    tokens = []
    comments = []
    for t in tokenize.generate_tokens(io.StringIO(source).readline):
        if t.type == tokenize.COMMENT:
            comments.append(t.string)
        elif t.type not in (
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.NL,
            tokenize.NEWLINE,
            tokenize.ENDMARKER,
        ):
            tokens.append(
                (
                    t.string,
                    offsets[t.start[0] - 1] + t.start[1],
                    offsets[t.end[0] - 1] + t.end[1],
                )
            )
    return tokens, comments


def _equivalent(left, right):
    def tree(text):
        if text.lstrip("\n").startswith((" ", "\t")):
            text = "if True:\n" + text
        return ast.dump(ast.parse(text, type_comments=True))

    try:
        return tree(left) == tree(right)
    except SyntaxError:
        return False


def _rebase(old, new, base, draft):
    """Use original gaps for unchanged tokens, proposed gaps inside inserted code."""
    if len(base) == len(draft):
        changes = [
            (i, i + 1, i, i + 1)
            for i, (x, y) in enumerate(zip(base, draft, strict=True))
            if x[0] != y[0]
        ]
    else:
        match = difflib.SequenceMatcher(
            None, [t[0] for t in base], [t[0] for t in draft]
        )
        changes = [
            (i, j, k, l) for tag, i, j, k, l in match.get_opcodes() if tag != "equal"
        ]
    cursor = 0
    parts = []
    for i, j, k, l in changes:
        if i == j:
            # Attach a new argument or expression to the previous token.
            start = end = base[i - 1][2] if i else 0
            value = new[draft[k - 1][2] if k else 0 : draft[l - 1][2]]
            if not i and l < len(draft):
                value += new[draft[l - 1][2] : draft[l][1]]
        elif k == l:
            start = base[i - 1][2] if i else 0
            end = base[j - 1][2] if i or j == len(base) else base[j][1]
            value = ""
        else:
            start, end = base[i][1], base[j - 1][2]
            value = new[draft[k][1] : draft[l - 1][2]]
            if j - i == l - k == 1:
                value = _literal(base[i][0], value)
        parts.extend((old[cursor:start], value))
        cursor = end
    return "".join(parts) + old[cursor:]


def _literal(old, new):
    if old == new:
        return old
    if old[:1] in ("'", '"') and new[:1] in ("'", '"'):
        if _equivalent(old, new):
            return old
        same_quote = old[0] + new[1:-1] + old[0]
        if (
            old[0] != new[0]
            and old[0] not in new[1:-1]
            and _equivalent(same_quote, new)
        ):
            return same_quote
    return new


def minimal_edit(original, candidate, request=""):
    """Prefer edits of individual tokens, but never change the proposed AST."""
    if not original.strip() or not candidate.strip():
        return candidate
    old, new = lf(original), lf(candidate)
    if old == new:
        return original
    if re.search(
        r"포매팅|포맷팅|자동 정렬|공백 정리|들여쓰기 수정|줄바꿈 변경|줄 간격 조정",
        request,
    ):
        return restore_endings(original, new)
    # Preserve the final newline and surrounding blank lines for generated edits.
    new = (
        old[: len(old) - len(old.lstrip("\n"))]
        + new.strip("\n")
        + old[len(old.rstrip("\n")) :]
    )
    try:
        base, comments = _tokens(old)
        draft, notes = _tokens(new)
        if not re.search("주석|코멘트|comment", request, re.IGNORECASE) and not (
            Counter(notes) - Counter(comments)
        ):
            rebuilt = _rebase(old, new, base, draft)
            if _equivalent(rebuilt, new) and _tokens(rebuilt)[1] == comments:
                return restore_endings(original, rebuilt)
        # Structural changes may add or remove lines. Restore matching physical
        # lines (including tabs, comments and trailing spaces) only if safe.
        a, b = old.split("\n"), new.split("\n")

        def key(line):
            return "".join(line.split())

        matcher = difflib.SequenceMatcher(None, list(map(key, a)), list(map(key, b)))
        for i, j, n in matcher.get_matching_blocks():
            b[j : j + n] = a[i : i + n]
        rebuilt = "\n".join(b)
        if _equivalent(rebuilt, new):
            new = rebuilt
        if Counter(comments) - Counter(_tokens(new)[1]) and not re.search(
            "주석|코멘트|comment", request, re.IGNORECASE
        ):
            raise ValueError("기존 주석이 사라지는 수정안을 보류했습니다.")
    except (SyntaxError, tokenize.TokenError):
        # Syntax repair may start from a file that cannot be tokenized.
        pass
    return restore_endings(original, new)
