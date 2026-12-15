"""Run the checked P1 chain on an injected page source. No sockets are opened."""
from engine.p1 import bounds, empty, limit, normalize, page, price, repeat, sort_rows, unique

PAGES = [
    [{"id": "A", "price": "12,000원"}, {"id": "B", "price": "9000원"}],
    [{"id": "A", "price": "12,000원"}, {"id": "C", "price": "15000원"}],
    [],
]


def collect(fetch, maximum=100):
    if not callable(fetch):
        raise ValueError("페이지 조회 함수가 필요합니다.")
    state = {"page": 1, "seen": [], "count": 0, "stop": False}
    rows = []
    while True:
        if limit(state, maximum)["stop"]:
            break
        batch = fetch(state["page"])
        state = {**state, "count": state["count"] + 1}
        if empty(batch):
            break
        state = repeat(state, batch)
        if state["stop"]:
            break
        rows.extend(batch)
        state = page(state)
    return rows


def product_rows(fetch=None):
    source = fetch or (lambda number: PAGES[number - 1] if number <= len(PAGES) else [])
    rows = normalize(collect(source))
    rows = price(rows, "price")
    rows = bounds(rows, "price", minimum=10000, inclusive=True)
    rows = unique(rows, ["id"], "first")
    return sort_rows(rows, ["price"], ascending=False)
