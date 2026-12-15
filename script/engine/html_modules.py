"""HTML transformations on local fixtures only. No fetching or script execution."""

import json
from collections import Counter
from io import StringIO
from urllib.parse import urljoin


def parse(data):
    from bs4 import BeautifulSoup

    if not isinstance(data, (str, bytes)):
        raise TypeError("HTML 문자열을 입력하세요.")
    return BeautifulSoup(data, "html.parser")


def selector(tag):
    from soupsieve import escape

    if tag.get("id"):
        return "#" + escape(tag["id"])
    return tag.name + "".join("." + escape(c) for c in tag.get("class", []))


def repeated(soup):
    counts = Counter(selector(tag) for tag in soup.find_all(True) if not tag.get("id"))
    return [(name, count) for name, count in counts.most_common() if count > 1]


def attr(tag, name, default=""):
    return tag.get(name, default) if tag is not None else default


def text(tag):
    return " ".join(tag.stripped_strings) if tag else ""


def href(tag):
    return attr(tag if tag.name == "a" else tag.select_one("a[href]"), "href")


def image(tag):
    return tag if tag.name == "img" else tag.select_one("img")


def lazy(tag):
    img = image(tag)
    return next(
        (
            attr(img, key)
            for key in ("data-src", "data-original", "data-lazy-src", "src")
            if attr(img, key)
        ),
        "",
    )


def srcset(tag):
    raw = attr(image(tag), "srcset")
    if "data:" in raw:
        raise ValueError("인라인 이미지 제외 후 입력하세요.")
    return [part.strip().split() for part in raw.split(",") if part.strip()]


def tables(soup):
    import pandas as pd

    return (
        pd.read_html(StringIO(str(soup)), flavor="lxml") if soup.find("table") else []
    )


def headings(frame):
    return [
        " / ".join(
            dict.fromkeys(
                str(x)
                for x in (key if isinstance(key, tuple) else (key,))
                if not str(x).startswith("Unnamed:")
            )
        )
        for key in frame.columns
    ]


def expand(soup):
    return [frame.fillna("").values.tolist() for frame in tables(soup)]


def metadata(soup):
    return {el["name"]: el["content"] for el in soup.select("meta[name][content]")}


def graph(soup):
    return {
        el["property"][3:]: el["content"]
        for el in soup.select('meta[property^="og:"][content]')
    }


def structured(soup):
    return [
        json.loads(el.string or "null")
        for el in soup.select('script[type="application/ld+json"]')
    ]


def clean(soup):
    copy = parse(str(soup))
    for el in copy.select("script,style,noscript"):
        el.decompose()
    return copy


def pairs(soup):
    result = {}
    for term in soup.select("dt"):
        value = term.find_next_sibling(["dt", "dd"])
        if value and value.name == "dd":
            result[text(term)] = text(value)
    return result


def classify(soup, css, empty_css):
    if soup.select_one(css):
        return "matched"
    return "empty" if soup.select_one(empty_css) else "selector_error"


HTML = {
    "HTM-01": parse,
    "HTM-02": repeated,
    "HTM-03": selector,
    "HTM-04": lambda tag, css: len(tag.select(css)),
    "HTM-05": lambda tag, css: tag.select(css),
    "HTM-06": lambda tag, css: tag.select_one(css),
    "HTM-07": text,
    "HTM-08": attr,
    "HTM-09": href,
    "HTM-10": lambda path, base: urljoin(base, path),
    "HTM-11": lambda tag: attr(image(tag), "src"),
    "HTM-12": lazy,
    "HTM-13": srcset,
    "HTM-14": tables,
    "HTM-15": headings,
    "HTM-16": expand,
    "HTM-17": metadata,
    "HTM-18": graph,
    "HTM-19": structured,
    "HTM-20": lambda tag: [
        text(el) for el in tag.select('.breadcrumb li,[aria-label="breadcrumb" i] li')
    ],
    "HTM-21": lambda tag: attr(
        tag.select_one("[rel~=next][href],a.next[href]"), "href"
    ),
    "HTM-22": lambda tag: attr(tag.select_one("link[rel~=canonical][href]"), "href"),
    "HTM-23": clean,
    "HTM-24": pairs,
    "HTM-25": classify,
}
