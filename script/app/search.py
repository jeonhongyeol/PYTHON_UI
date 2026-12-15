import json
import re
from pathlib import Path

TOPICS = json.loads(Path(__file__).with_name("knowledge.json").read_text("utf-8"))
GROUPS = {"크롤링": ("크롤", "스크래핑", "웹수집", "html", "crawler"),
          "pandas": ("판다스", "pandas", "데이터프레임", "dataframe"),
          "파이썬": ("파이썬", "python")}


def search(question):
    """Return a single strong answer, competing choices, or an empty list."""
    query = re.sub(r"\s+", "", question.lower())
    for topic in TOPICS:
        if query == topic["title"].lower().replace(" ", ""):
            return [topic]
    if re.search("결측|빈값|빈칸|nan|null", query):
        if re.search("제거|삭제|버리|지우", query):
            query += "dropna"
        elif re.search("채우|채워|대체|바꾸", query):
            query += "fillna"
    scores = []
    for topic in TOPICS:
        # A file format or a sample column is weaker evidence than an operation.
        hits = [1 if key in ("csv", "상품명", "가격", "상품", "제품") else len(key)
                for key in topic["keys"].split() if key in query]
        if hits:
            score = max(hits) + len(hits)
            if topic["id"] == "products" and re.search("크롤|수집|추출|긁", query):
                score += 3
            scores.append((score, topic))
    if scores:
        scores.sort(key=lambda pair: -pair[0])
        return [item for score, item in scores if score == scores[0][0]]
    for group, words in GROUPS.items():
        if any(word in query for word in words):
            return [item for item in TOPICS if item["group"] == group]
    return []
