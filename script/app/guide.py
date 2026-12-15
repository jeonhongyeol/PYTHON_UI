"""파일에 담긴 실습 문답을 제목과 동의어로 검색한다."""

import json
from app.chrome_policy import preference, chrome_request, example
import re
from pathlib import Path
from unicodedata import normalize


def _compact(text: str) -> str:
    return re.sub(r"[\W_]+", "", normalize("NFKC", text).casefold())


def _load():
    groups = json.loads(Path(__file__).with_name("guide.json").read_text("utf-8"))
    topics, index = [], []
    for mode, entries in groups.items():
        for entry in entries:
            title = _compact(entry["title"])
            aliases = {_compact(word) for word in entry["aliases"].split()}
            topics.append({"mode": mode, "title": entry["title"],
                           "answer": entry["answer"], "code": entry["code"]})
            index.append((title, aliases))
    return topics, index


TOPICS, _INDEX = _load()
_CONTEXT = {
    "selenium": {"selenium", "셀레늄", "셀레니움", "셀레니엄", "dascommon"},
    "api": {"requests", "api", "판다스", "pandas", "리퀘스트"},
}


def search(query: str, mode: str = "", limit: int = 5) -> list[dict]:
    """정확한 제목과 동의어를 우선하고, 도구명은 문맥으로 사용한다."""
    text = _compact(query).replace("셀리늄", "셀레늄").replace("세리늄", "셀레늄")
    if not text or limit <= 0:
        return []
    if mode != "api" and not preference(query) and (mode == "selenium" or chrome_request(query) or "공통" in query):
        return [{"mode":"selenium", "title":"독립 Chrome Selenium", "answer":"공통 모듈을 제외하고 finally에서 종료합니다.", "code":example(False)}]
    # get이 target에, id가 video에 포함되는 식의 오탐을 막는다.
    tokens = set(re.findall(r"[a-z0-9]+", normalize("NFKC", query).casefold()))
    def matches(word):
        if word.isascii() and len(word) <= 4:
            return word in tokens or word == text
        return word in text

    hints = {key for key, words in _CONTEXT.items() if any(map(matches, words))}
    original = text
    if "대기" in text and not re.search("대기간격|문구대기|결과대기|사라|페이지|로딩", text):
        text += "타임아웃"
    if re.search(r"(결측[치값]?|빈값|빈칸|null|nan)(을|를)?(삭제|제거|지우|버리)", text):
        text += "dropna"
    scores = []
    for topic, (title, aliases) in zip(TOPICS, _INDEX):
        if mode and topic["mode"] != mode:
            continue
        if original == title:
            return [topic.copy()]
        hits = set(filter(matches, aliases))
        if hits or title in text:
            specific = hits - _CONTEXT[topic["mode"]]
            score = (text in aliases, title in text, bool(specific), topic["mode"] in hints,
                     max(map(len, specific), default=0), len(specific))
            scores.append((score, topic))
    scores.sort(key=lambda pair: pair[0], reverse=True)
    if mode != "api" and chrome_request(query) and not any(t["mode"] == "selenium" for _,t in scores):
        return [{"mode":"selenium","title":"VALID · Chrome 공통 입수", "answer":"실행 파일 옆에 das_common.py를 두고 with 블록을 사용하세요.", "code":example()}]
    return [topic.copy() for _, topic in scores[:limit]]
