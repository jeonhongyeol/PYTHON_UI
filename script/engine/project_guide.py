"""Read-only project guide lookup; no model load, network or HTML execution."""
import os
import re
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlsplit

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
ALIASES = {"asil": ("아실", "아파트실거래가", "아파트 실거래가"), "checklist": ("체크리스트", "점검", "재실행", "스케줄", "매뉴얼", "메뉴얼")}
PERIOD = re.compile(r"입수\s*기간|수집\s*기간|대상\s*기간|제공\s*기간|시작\s*일|종료\s*일|기간")
SCREEN = re.compile(r"스크린\s*샷|캡처|스크린\s*캡처|화면\s*(?:보여|이미지)|screenshot", re.I)
DOC = re.compile(r"설명|정보|데이터셋|입수\s*기간|수집\s*기간|기간|사이트|url|주소|api|가이드|점검|재실행|스케줄|매뉴얼|메뉴얼|어떤|무엇", re.I)
EDIT = re.compile(r"코드\s*(?:작성|수정|생성|변경|만들)|함수\s*(?:작성|수정)|오류\s*수정")

class GuideHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if not self.hidden:
            attrs = dict(attrs)
            if tag == "img":
                self.images.append(attrs.get("src") or "")
            if tag == "a" and (attrs.get("href") or "").startswith(("http://", "https://")):
                self.parts.extend([" ", attrs["href"], " "])
            if tag in {"p", "div", "tr", "li", "br", "h1", "h2", "h3", "section", "dt", "dd"}:
                self.parts.append("\n")
            if tag in {"td", "th"}:
                self.parts.append(" | ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag in {"p", "div", "tr", "li", "h1", "h2", "h3", "section"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

def safe_path(base, relative):
    base = Path(base)
    path = base / relative
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("잘못된 자료 경로")
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError("자료 폴더 밖의 경로")
    for part in [base, *path.parents, path]:
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("링크 자료는 제외합니다.")
    return path

class ProjectGuide:
    def __init__(self, root):
        self.root = Path(root)
        self.base = self.root / "SITE_GUIDE" / "web"
        self.ocr = None

    def projects(self):
        if not self.base.is_dir():
            return []
        try:
            names = []
            for p in self.base.iterdir():
                try:
                    if not p.name.startswith(".") and safe_path(self.base, p.name).is_dir():
                        names.append(p.name)
                except (OSError, ValueError):
                    continue
            return names
        except (OSError, ValueError):
            return []

    def match(self, question):
        q = question.casefold()
        matches = []
        for name in self.projects():
            key = name.casefold()
            if re.search(r"(?<![a-z0-9_])" + re.escape(key) + r"(?![a-z0-9_])", q) or any(a in q for a in ALIASES.get(key, ())):
                matches.append(name)
        actual = [n for n in matches if n.casefold() != "checklist"]
        return actual[0] if len(actual) == 1 else (matches[0] if len(matches) == 1 else None)

    def files(self, name):
        folder = safe_path(self.base, name)
        count = 0
        for current, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = [d for d in dirs if not d.startswith(".") and not (Path(current)/d).is_symlink() and not getattr(Path(current)/d, "is_junction", lambda: False)()]
            for filename in sorted(files):
                count += 1
                if count > 2000:
                    return
                p = Path(current)/filename
                try:
                    yield safe_path(self.base, p.relative_to(self.base))
                except (ValueError, OSError):
                    continue

    def read(self, path):
        if path.stat().st_size > 512 * 1024:
            return "", []
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp949", errors="replace")
        if path.suffix.lower() in {".html", ".htm"}:
            parser = GuideHTML()
            parser.feed(text)
            return "".join(parser.parts), parser.images
        return text, []

    def learn_checklist_images(self, cancelled=lambda: False):
        counts = {}
        if self.ocr is None:
            return counts
        for name in self.projects():
            if name.casefold() != "checklist":
                continue
            for path in self.files(name):
                if cancelled():
                    raise InterruptedError("이미지 학습 중단")
                if path.suffix.lower() in IMAGE_TYPES:
                    try:
                        _, status = self.ocr.text(path)
                    except (OSError, ValueError):
                        status = "OCR 파일 오류"
                    counts[status] = counts.get(status, 0) + 1
        return counts

    def answer(self, question):
        if EDIT.search(question) or not (DOC.search(question) or SCREEN.search(question)):
            return None
        name = self.match(question)
        if not name:
            return None
        images, candidates, docs = [], [], []
        for path in self.files(name):
            suffix = path.suffix.lower()
            relative = path.relative_to(self.base).as_posix()
            if suffix in IMAGE_TYPES and path.stat().st_size <= 10 * 1024**2:
                images.append(relative)
                if name.casefold() == "checklist" and self.ocr is not None:
                    try:
                        ocr_text = self.ocr.cached(path)
                    except (OSError, ValueError):
                        ocr_text = ""
                    terms = re.findall(r"[가-힣]{2,}|[a-zA-Z]{2,}", question)
                    for line in ocr_text.splitlines():
                        score = sum(t.casefold() in line.casefold() for t in terms)
                        if score:
                            candidates.append((score, relative, "이미지 OCR (원본 확인 필요): " + line[:800]))
            if suffix not in {".txt", ".html", ".htm"}:
                continue
            try:
                text, refs = self.read(path)
            except (OSError, ValueError):
                continue
            docs.append(relative)
            lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
            for i, line in enumerate(lines):
                if PERIOD.search(question):
                    score = 10 if PERIOD.search(line) else 0
                else:
                    terms = re.findall(r"[가-힣]{2,}|[a-zA-Z]{2,}", question)
                    score = sum(t.casefold() in line.casefold() for t in terms)
                if score:
                    snippet = "\n".join(lines[max(0,i-1):i+3])[:900]
                    candidates.append((score, relative, snippet))
            for ref in refs:
                try:
                    u = urlsplit(ref)
                except ValueError:
                    continue
                if u.scheme or u.netloc or not u.path:
                    continue
                try:
                    target = (path.parent / unquote(u.path)).resolve()
                    rel = target.relative_to(self.base)
                    if rel.parts[0] == name and target.suffix.lower() in IMAGE_TYPES and safe_path(self.base, rel).is_file() and target.stat().st_size <= 10*1024**2:
                        images.append(rel.as_posix())
                except (ValueError, OSError):
                    pass
        label = "운영 가이드" if name.casefold() == "checklist" else "입수 프로젝트"
        code = self.root / name
        linked = name.casefold() != "checklist" and code.is_dir() and not code.is_symlink()
        intro = f"{name} · {label}\n문서: SITE_GUIDE/web/{name}"
        if linked:
            intro += f"\n연결 코드 폴더: {name}/"
        if SCREEN.search(question):
            unique = list(dict.fromkeys(images))
            return {"text": intro + (f"\n로컬 이미지 {len(unique)}개 중 최대 12개를 표시합니다." if unique else "\n등록된 로컬 스크린샷을 찾지 못했습니다."), "guide_images": [{"url": "/guide-image/" + quote(p), "label": p} for p in unique[:12]]}
        selected = []
        for score, relative, snippet in sorted(candidates, key=lambda x: -x[0]):
            if snippet not in [v[1] for v in selected]:
                selected.append((relative, snippet))
            if len(selected) == 4:
                break
        return {"text": intro + ("\n\n" + "\n\n".join(f"출처: SITE_GUIDE/web/{p}\n{s}" for p,s in selected) if selected else "\n질문에 해당하는 명시적 문서 근거를 찾지 못했습니다. 입수기간을 추정하지 않습니다."), "guide_sources": docs[:12], "guide_images": [{"url": "/guide-image/" + quote(p), "label": p} for p in dict.fromkeys(p for p, _ in selected) if Path(p).suffix.lower() in IMAGE_TYPES]}

    def image(self, relative):
        path = safe_path(self.base, unquote(relative))
        mime = IMAGE_TYPES.get(path.suffix.lower())
        if not mime or not path.is_file() or path.stat().st_size > 10*1024**2:
            raise ValueError("지원하지 않는 이미지")
        return path.read_bytes(), mime
