"""Shared operations for the offline preview and standalone scripts."""
from inspect import getsource
from io import BytesIO, StringIO
from urllib.parse import urljoin, urlsplit

import pandas as pd
from bs4 import BeautifulSoup
from soupsieve import SelectorSyntaxError


def products(html, card, name, price):
    rows = []
    for item in BeautifulSoup(html, "html.parser").select(card):
        label = item.select_one(name)
        value = item.select_one(price)
        if label and value:
            rows.append({"상품명": label.get_text(strip=True),
                         "가격": value.get_text(strip=True)})
    if not rows:
        raise ValueError("상품이 없습니다. 카드와 내부 이름·가격 선택자를 확인하세요.")
    return pd.DataFrame(rows)


def links(html, url, selector):
    tags = BeautifulSoup(html, "html.parser").select(selector)
    rows = [{"제목": tag.get_text(strip=True), "링크": urljoin(url, tag["href"])}
            for tag in tags if tag.get("href")]
    if not rows:
        raise ValueError("링크가 없습니다. href가 있는 a 태그를 선택하세요.")
    return pd.DataFrame(rows)


def preview(html):
    return pd.DataFrame({"HTML 앞부분": [html[:200]]})


def first(df, count):
    return df.head(count)


def filter_rows(df, column, limit):
    values = pd.to_numeric(df[column], errors="coerce")
    return df.loc[values >= limit]


def missing(df, column, value):
    if pd.api.types.is_numeric_dtype(df[column]):
        value = float(value)
    return df.fillna({column: value})


def dropna(df, column):
    return df.dropna(subset=[column])


def duplicates(df, column):
    return df.drop_duplicates(subset=[column])


def group(df, category, column):
    if category == column:
        raise ValueError("서로 다른 열을 지정하세요.")
    df[column] = pd.to_numeric(df[column])
    return df.groupby(category, as_index=False)[column].sum()


def merge(df, other, column):
    return df.merge(other, on=column, how="left", validate="many_to_one")


def sort(df, column):
    return df.sort_values(column, ascending=False)


def columns(df):
    return pd.DataFrame([{"원본": repr(key), "공백 제거": key.strip()} for key in df.columns])


def loop(items):
    return [{"번호": i, "항목": text.strip()} for i, text in enumerate(items.split(","), 1)]


def lines(stream):
    return [{"내용": line.rstrip("\r\n")} for line in stream]


def convert(text):
    try:
        return [{"결과": int(text)}]
    except ValueError:
        return [{"결과": "정수로 변환할 수 없습니다."}]


URL = ("페이지 URL", "https://example.com/shop/")
CARD = [("상품 카드", ".product"), ("상품명", ".name"), ("가격", ".price")]
PRICE = ("기준 열", "가격")
CSV = ("CSV 경로", "data.csv")
FIELDS = {
    "products": [URL, *CARD, ("저장 경로", "products.csv")],
    "pages": [("페이지 URL", URL[1]+"?page={page}"), ("페이지 수", "2"), *CARD],
    "links": [URL, ("링크 선택자", "a[href]")], "request": [URL],
    "csv": [CSV, ("행 수", "3"), ("인코딩", "utf-8")],
    "excel": [("엑셀 경로", "data.xlsx"), ("저장 경로", "result.xlsx")],
    "filter": [CSV, PRICE, ("최솟값", "5000")],
    "missing": [CSV, PRICE, ("채울 값", "0")],
    "dropna": [CSV, PRICE], "duplicates": [CSV, ("기준 열", "상품명")],
    "group": [CSV, ("그룹 열", "분류"), ("합계 열", "가격")],
    "merge": [CSV, ("두 번째 CSV", "info.csv"), ("공통 열", "분류")],
    "sort": [CSV, PRICE], "columns": [CSV],
    "loop": [("목록", "연필, 노트, 컵")], "file": [("파일 경로", "memo.txt")],
    "error": [("입력값", "123")],
}
OPS = {"products": products, "pages": products, "links": links, "request": preview,
       "csv": first, "filter": filter_rows, "missing": missing, "dropna": dropna,
       "duplicates": duplicates, "group": group, "merge": merge, "sort": sort,
       "columns": columns, "loop": loop, "file": lines, "error": convert}
DATA = "분류,상품명,가격\n문구,연필,1000\n문구,노트,5000\n생활,컵,9000\n생활,접시,\n문구,연필,1000\n"
INFO = "분류,담당\n문구,지민\n생활,수현\n"
HTML = [
    f'<article class="product"><a class="name" href="/{i}">{name}</a>'
    f'<span class="price">{price}</span></article>'
    for i, (name, price) in enumerate([("연필", 1000), ("노트", 5000), ("컵", 9000)], 1)
]
PAGES = ["\n".join(HTML[:2]), HTML[2]]
MEMO = "오늘의 목록\n연필 두 자루\n노트 한 권"


def fixture(key):
    if key in ("products", "request", "links", "pages"):
        return "\n\n".join(PAGES) if key == "pages" else PAGES[0]
    if key == "file":
        return MEMO
    if key in ("loop", "error"):
        return "위 입력값을 그대로 사용합니다."
    return DATA + ("\n" + INFO if key == "merge" else "")


def validate(key, args):
    if not all(v.strip() for v in args):
        raise ValueError("빈 입력란을 채워 주세요.")
    if key in ("products", "request", "links", "pages"):
        url = urlsplit(args[0])
        if url.scheme not in ("https", "http") or not url.hostname:
            raise ValueError("http 또는 https 주소를 입력하세요.")
    if key == "pages" and "{page}" not in args[0]:
        raise ValueError("주소에 {page}를 넣으세요.")
    if key in ("pages", "csv"):
        if not args[1].isdecimal() or not 1 <= int(args[1]) <= 100:
            raise ValueError("1~100 사이의 정수를 입력하세요.")
        args[1] = int(args[1])
    if key == "filter":
        import math
        args[2] = float(args[2])
        if not math.isfinite(args[2]):
            raise ValueError("유한한 숫자를 입력하세요.")
    return args


def sample(key, values):
    args = validate(key, list(values))
    try:
        if key == "pages":
            return pd.concat([products(page, *args[2:]) for page in PAGES[:args[1]]],
                             ignore_index=True)
        if key == "products":
            return products(PAGES[0], *args[1:4])
        if key == "links":
            return links(PAGES[0], *args)
    except SelectorSyntaxError as error:
        raise ValueError("CSS 선택자 문법을 확인하세요. 예: .product 또는 a[href]") from error
    if key == "request":
        return preview(PAGES[0])
    if key == "file":
        return pd.DataFrame(lines(StringIO(MEMO)))
    if key in ("loop", "error"):
        return pd.DataFrame(OPS[key](*args))
    df = pd.read_csv(StringIO(DATA), encoding=args[2] if key == "csv" else "utf-8")
    if key == "excel":
        buf = BytesIO()
        df.to_excel(buf, index=False)
        buf.seek(0)
        return pd.read_excel(buf)
    if key == "merge":
        return merge(df, pd.read_csv(StringIO(INFO)), args[2])
    return OPS[key](df, *args[1:2] if key == "csv" else args[1:])


def script(key, values):
    args = validate(key, list(values))
    a = [repr(value) for value in args]
    imports = ["import pandas as pd"]
    body = []
    if key in ("products", "pages", "links", "request"):
        imports += ["import requests", "from bs4 import BeautifulSoup"]
        if key == "links":
            imports.append("from urllib.parse import urljoin")
        if key == "pages":
            imports.append("import time")
            body = ["frames = []", f"for page in range(1, {a[1]} + 1):",
                    "    if page > 1:", "        time.sleep(2)",
                    f"    url = {a[0]}.replace('{{page}}', str(page))",
                    "    response = requests.get(url, timeout=10)",
                    "    response.raise_for_status()",
                    f"    frames.append(products(response.text, {', '.join(a[2:])}))",
                    "result = pd.concat(frames, ignore_index=True)"]
        else:
            body = [f"url = {a[0]}", "response = requests.get(url, timeout=10)",
                    "response.raise_for_status()"]
            if key == "products":
                body += [f"result = products(response.text, {', '.join(a[1:4])})",
                         f"result.to_csv({a[4]}, index=False, encoding='utf-8-sig', mode='x')"]
            elif key == "links":
                body.append(f"result = links(response.text, response.url, {a[1]})")
            else:
                body.append("result = preview(response.text)")
    elif key == "excel":
        body = [f"result = pd.read_excel({a[0]})", f"with open({a[1]}, 'xb') as out:",
                "    result.to_excel(out, index=False, engine='openpyxl')"]
    elif key == "file":
        imports = []
        body = [f"with open({a[0]}, encoding='utf-8') as stream:", "    result = lines(stream)"]
    elif key in ("loop", "error"):
        imports = []
        body = [f"result = {OPS[key].__name__}({a[0]})"]
    else:
        encoding = f", encoding={a[2]}" if key == "csv" else ""
        body = [f"df = pd.read_csv({a[0]}{encoding})"]
        params = a[1:]
        if key == "csv":
            params = [a[1]]
        if key == "merge":
            body.append(f"other = pd.read_csv({a[1]})")
            params = ["other", a[2]]
        body.append(f"result = {OPS[key].__name__}({', '.join(['df', *params])})")
    source = getsource(OPS[key]) if key in OPS else ""
    return "\n".join([*imports, "", source, *body, "print(result)", ""]).lstrip()
