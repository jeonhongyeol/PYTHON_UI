"""Compare observed public requests and remember UI choices without saving payloads."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing

from . import fetcher_screen as fs


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def preference(root, state, body):
    """Save hashes of individual choices, never URLs, query bodies or responses."""
    url = fs._page_url(body.get("url"))
    groups = body.get("controls")
    if not isinstance(groups, list) or len(groups) > 40:
        raise ValueError("조회 조건을 다시 확인하세요.")
    site = _digest([str(root), url.split("#")[0]])
    choices = {}
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("options"), list):
            raise ValueError("조회 조건을 다시 확인하세요.")
        key = group.get("key")
        if not isinstance(key, str) or len(group["options"]) > 500:
            raise ValueError("조회 조건을 다시 확인하세요.")
        choices[key] = {
            opt["token"]: _digest([key, opt.get("value"), opt.get("label")])
            for opt in group["options"]
            if isinstance(opt, dict) and isinstance(opt.get("token"), str)
        }
    with closing(sqlite3.connect(state / "fetcher_choices.db", timeout=2)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings(site TEXT PRIMARY KEY, prefs TEXT NOT NULL)"
        )
        if body.get("phase") == "remember":
            selected = set()
            for group in groups:
                tokens = group.get("selected")
                for token in tokens if isinstance(tokens, list) else [tokens]:
                    if token in choices[group["key"]]:
                        selected.add(choices[group["key"]][token])
            settings = {
                "values": sorted(selected),
                "format": "json" if body.get("format") == "json" else "csv",
                "years": bool(body.get("years")),
                "all": [_digest(k) for k in choices if k in body.get("all", [])],
            }
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES (?,?)",
                (site, json.dumps(settings)),
            )
            return {"saved": True}
        row = db.execute("SELECT prefs FROM settings WHERE site=?", (site,)).fetchone()
    if not row:
        return {}
    settings = json.loads(row[0])
    result = {}
    matched = set()
    for group in groups:
        key = group["key"]
        valid = [t for t, h in choices[key].items() if h in settings["values"]]
        matched.update(choices[key][t] for t in valid)
        if valid:
            result[key] = valid if group.get("multiple") else valid[0]
    if not settings["values"] or len(matched) != len(settings["values"]):
        return {}
    return {
        "choices": result,
        "format": settings["format"],
        "years": settings["years"],
        "all": [k for k in choices if _digest(k) in settings["all"]],
    }


def _identity(api):
    return tuple(
        api.get(k) for k in ("url", "method", "media", "columns", "table_selector")
    )


def _request(api):
    return [api.get("params") or {}, api.get("json")]


def verify(view, options, observe):
    """Probe real option branches. Never invent a Cartesian product from one page."""
    template = options.get("api")
    if not isinstance(template, dict):
        raise ValueError("확인할 자료를 선택하세요.")
    axes = options.get("all", [])
    field = options.get("field")
    if not isinstance(axes, list) or len(axes) > 4:
        raise ValueError("한 번에 네 종류까지 모두 받을 수 있습니다.")
    rows = []
    seen = set()
    deadline = time.monotonic() + 76
    probes = 1

    def probe(selection):
        nonlocal probes
        if probes >= 32 or time.monotonic() >= deadline:
            raise ValueError(
                "확인할 조합이 너무 많습니다. 일부 항목을 선택해 다시 시도하세요. 부분 코드는 만들지 않았습니다."
            )
        probes += 1
        return observe(selection)

    def choose(page):
        candidates = [
            a for a in page.get("candidates", []) if _identity(a) == _identity(template)
        ]
        if not page.get("capture") or len(candidates) != 1:
            raise ValueError(
                "같은 자료의 수치 응답을 확인하지 못했습니다. 조회 조건을 다시 확인하세요."
            )
        return candidates[0]

    def visit(page, selection, remaining, labels):
        controls = {g["key"]: g for g in page["report_controls"]}
        if remaining:
            key, *rest = remaining
            group = controls.get(key)
            if not group or group["multiple"] or key.startswith("year:"):
                raise ValueError(
                    "연동 항목이 바뀌었습니다. 화면에서 조건을 다시 선택하세요."
                )
            items = [
                o
                for o in group["options"]
                if o["label"].strip().casefold()
                not in {
                    "선택",
                    "선택하세요",
                    "전체",
                    "전체 선택",
                    "all",
                    "select",
                    "please select",
                }
            ]
            if not items:
                raise ValueError("조회 가능한 세부 항목이 없습니다.")
            for opt in items:
                next_selection = {**selection, key: opt["token"]}
                # A changed parent determines which child tokens actually exist.
                next_selection = {
                    k: v for k, v in next_selection.items() if k not in rest
                }
                child = (
                    page if opt["token"] == group["selected"] else probe(next_selection)
                )
                visit(child, next_selection, rest, [*labels, opt["label"]])
            return
        for k, v in selection.items():
            if k not in controls or controls[k]["selected"] != v:
                raise ValueError(
                    "사이트가 선택값을 바꿨습니다. 연동 조건을 다시 선택하세요."
                )
        api = choose(page)
        years = []
        if field:
            annual = [g for k, g in controls.items() if k.startswith("year:")]
            if len(annual) != 1:
                raise ValueError("연도 항목을 하나로 확인하지 못했습니다.")
            group = annual[0]
            years = [o for o in group["options"] if o["token"] != group["selected"]]
            if not years:
                raise ValueError("비교할 다른 연도가 없습니다.")
            other = years[0]
            check = probe({**selection, group["key"]: other["token"]})
            other_api = choose(check)
            jobs = fs._fiscal_jobs(
                page, api, api.get("params") or {}, api.get("json"), field
            )
            expected = next((j for j in jobs if j["year"] == other["year"]), None)
            if (
                not expected
                or _request(expected) != _request(other_api)
                or _request(api) == _request(other_api)
            ):
                raise ValueError(
                    "두 연도의 요청이 연도 외에도 달라졌습니다. 선택한 연도만 받거나 다른 자료를 선택하세요."
                )
        else:
            jobs = [{"params": api.get("params", {}), "json": api.get("json")}]
        for job in jobs:
            signature = _digest(_request(job))
            if signature in seen:
                raise ValueError(
                    "선택을 바꿔도 같은 요청이 전송됩니다. 중복 입수를 막기 위해 중단했습니다."
                )
            seen.add(signature)
            if len(rows) >= fs.MAX_CALLS:
                raise ValueError("조회가 500건을 넘습니다. 항목을 줄여 주세요.")
            rows.append(
                {
                    "item": "-".join(labels)[:100],
                    "year": job.get("year", ""),
                    "params": job["params"],
                    "json": job.get("json"),
                }
            )

    if _request(choose(view)) != _request(template):
        raise ValueError("화면의 요청이 이전과 달라졌습니다. 자료를 다시 조회하세요.")
    visit(view, dict(options.get("selection", {})), axes, [])
    return {"verified_rows": rows, "probes": probes}
