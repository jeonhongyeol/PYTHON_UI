"""Offline chat recipes. Only trusted templates are written, never client code."""
import json
import os
import re
from pathlib import Path

from app.facts import STYLE_LABEL, choose_style, learned_period_note
from app.project import linked
from app.chrome_policy import chrome_request, preference, OFF, ON
from app.safety import NAME, ROWS, contains_secret, exclusive_write, json_value, public_https

TEMPLATES = Path(__file__).parent / "templates"
RESERVED = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", re.I)
DEFAULT = {"style": "", "use_common": True, "agency": "기관", "job": "sample", "kind": "both", "timeout": 20,
           "retry": 1, "encoding": "utf-8-sig", "method": "GET", "rows": "",
           "columns": [], "url": "https://example.invalid/api"}


def identifier(value):
    if not isinstance(value, str) or not value.isidentifier() or len(value) > 50 or RESERVED.fullmatch(value):
        raise ValueError("기관명과 작업명은 한글·영문·숫자·밑줄을 사용하고 숫자로 시작하지 마세요.")
    return value


def column_name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value) or value.startswith("_"):
        raise ValueError("열 이름은 문자로 시작하는 40자 이하여야 합니다.")
    return value


def config_for(spec, raw):
    if not raw:
        raw = {"targets": [{"name": spec["job"], "url": spec["url"]}]}
    if not isinstance(raw, dict) or set(raw) - {"common_params", "targets"}:
        raise ValueError("설정은 common_params, targets 형태의 JSON으로 넣어 주세요.")
    common, targets = raw.get("common_params", {}), raw.get("targets")
    if not isinstance(common, dict) or not isinstance(targets, list) or not 1 <= len(targets) <= 50:
        raise ValueError("common_params는 객체, targets는 1~50개 항목의 배열이어야 합니다.")
    common = json_value(common)
    if contains_secret(json.dumps(raw, ensure_ascii=False)):
        raise ValueError("인증정보는 설정에 넣지 마세요.")
    names, output = set(), []
    for t in targets:
        if not isinstance(t, dict) or set(t) - {"name", "url", "method", "params", "rows", "columns"}:
            raise ValueError("대상 항목: name, url, method, params, rows, columns만 지원합니다.")
        name = identifier(t.get("name"))
        if name.casefold() in names:
            raise ValueError("중복된 파일명입니다.")
        names.add(name.casefold())
        item = {k: t.get(k, spec[k]) for k in ("method", "rows", "columns")}
        item.update(name=name, url=public_https(t.get("url")), params=json_value(t.get("params", {})))
        if (item["method"] not in ("GET", "POST") or not isinstance(item["rows"], str)
                or (item["rows"] and not ROWS.fullmatch(item["rows"]))
                or not isinstance(item["columns"], list)):
            raise ValueError("method, rows 또는 columns 형식을 확인하세요.")
        item["columns"] = [column_name(c) for c in item["columns"]]
        output.append(item)
    # Lift only identical JSON values present in every request, preserving types.
    if len(output) > 1:
        for key, value in list(output[0]["params"].items()):
            if all(key in t["params"] and json.dumps(t["params"][key], sort_keys=True)
                   == json.dumps(value, sort_keys=True) for t in output):
                common[key] = json_value(value)
                for t in output:
                    del t["params"][key]
    return {"common_params": common, "targets": output}


def wants_generation(question, previous):
    """Only explicit collect/parse requests or continued edits enter generation."""
    compact = re.sub(r"\s+", "", question.casefold())
    job = re.search(r"\b([CP])30_(\w+?)(?:\.py|\s|$)", question, re.I)
    explicit = bool(job or chrome_request(question) or re.search(r"입수|수집|파싱|c30|p30", compact))
    action = bool(re.search(r"작성|만들|생성|짜줘|미리보기", compact))
    save = bool(re.search(r"파일(?:로)?(?:생성|저장)|craweld에저장", compact))
    cancel = bool(re.search(r"말고|하지마|하지않|저장없이|생성없이|보여만", compact))
    edit = bool(previous) and bool(re.search(
        r"\d+초|재시도|인코딩|cp949|utf-8|기관명|작업명|목록경로|컬럼|columns|https://", question, re.I))
    if previous and (OFF.search(compact) or ON.search(compact)):
        edit = True
    if cancel and re.search(r"말고|하지마|하지않|저장없이|생성없이|보여만", OFF.sub("",compact)):
        save = False
    if (explicit and (action or save)) or (previous and (save or edit)):
        return job, save
    return None


def generate(question, previous, config_text, output, projects=None):
    decision = wants_generation(question, previous)
    if not decision:
        return None
    job, save = decision
    compact = re.sub(r"\s+", "", question.casefold())
    if not isinstance(previous, dict) or set(previous) - DEFAULT.keys():
        raise ValueError("새 대화에서 다시 시작하세요.")
    spec = {**DEFAULT, **previous}
    if job:
        spec["job"] = job[2]
    collect = re.search("입수|수집|c30", compact)
    parse = re.search("파싱|p30", compact)
    if chrome_request(question) and "p30" not in compact and not collect:
        collect, parse = True, None
    if collect or parse:
        spec["kind"] = "both" if collect and parse else "collect" if collect else "parse"
    for key, pattern in {
        "agency": r"기관(?:명)?\s*[:=]\s*([^\s,]+)", "job": r"작업명\s*[:=]\s*([^\s,]+)",
        "rows": r"(?:목록경로|경로|rows)\s*[:=]\s*([\w.]+)", "url": r"(https?://[^\s]+)",
    }.items():
        if match := re.search(pattern, question, re.I):
            spec[key] = match[1]
    if match := re.search(r"(?:컬럼|열|columns)\s*[:=]\s*([\w,]+)", question, re.I):
        spec["columns"] = match[1].split(",")
    if match := re.search(r"(-?\d+)초", compact):
        spec["timeout"] = int(match[1])
    if match := re.search(r"재시도(-?\d+)(?:번|회)?", compact):
        spec["retry"] = int(match[1])
    if match := re.search(r"cp949|utf-8-sig|utf-8", compact):
        spec["encoding"] = match[0]
    if match := re.search(r"\b(GET|POST)\b", question, re.I):
        spec["method"] = match[1].upper()
    if (type(spec["timeout"]) is not int or not 1 <= spec["timeout"] <= 120
            or type(spec["retry"]) is not int or not 0 <= spec["retry"] <= 5
            or spec["encoding"] not in ("cp949", "utf-8", "utf-8-sig")
            or spec["kind"] not in ("both", "collect", "parse")):
        raise ValueError("대기 1~120초, GET 재시도 0~5회, CSV 인코딩을 확인하세요.")
    agency, name = identifier(spec["agency"]), identifier(spec["job"])
    if not isinstance(config_text, str) or len(config_text.encode()) > 64000:
        raise ValueError("설정은 64 KB 이하로 넣어 주세요.")
    try:
        raw = json.loads(config_text) if config_text.strip() else None
    except json.JSONDecodeError as exc:
        raise ValueError("설정 JSON 형식을 확인하세요.") from exc
    if config_text.strip() and not raw:
        raise ValueError("비어 있는 설정입니다.")
    config = config_for(spec, raw)
    style, reason = choose_style(question, projects or [])
    continued = previous and not re.search(r"입수|수집|파싱|c30|p30|requests|html|\bapi\b", question, re.I)
    if continued and isinstance(previous.get("style"), str) and previous["style"] in STYLE_LABEL and not chrome_request(question):
        style = previous["style"]
        reason = "이전 초안의 입수 방식을 유지합니다."
    spec["style"] = style
    spec["use_common"] = preference(question, previous.get("use_common") is not False if continued else True)
    standalone = style == "selenium" and not spec["use_common"]
    if standalone:
        reason = "요청에 따라 Chrome WebDriver를 직접 열고 finally에서 닫습니다."
    templates = {"api": "collect.py", "html": "collect_html.py", "selenium": "collect_valid.py"}
    files = {}
    for kind, prefix in (("collect", "C30"), ("parse", "P30")):
        if spec["kind"] not in (kind, "both"):
            continue
        filename = templates[style] if kind == "collect" else "parse.py"
        source = (TEMPLATES / filename).read_text(encoding="utf-8")
        if kind == "parse" and style == "selenium" and spec["kind"] == "both":
            source = source.replace("crawled JSON", "crawled 텍스트").replace('name + ".json"', 'name + ".txt"')
            source = source.replace('rows = json.loads(raw.decode("utf-8-sig"))', 'rows = [{"text": raw.decode("utf-8-sig")}]')
        if kind == "collect" and style == "selenium":
            if standalone:
                source = source.replace("from das_common import das_common", "from selenium import webdriver")
                source = source.replace("das_common.py 공통 함수만 사용합니다.", "독립 Chrome Selenium 방식입니다.")
                start = source.index("    with das_common(")
                end = source.index("\n\ndef main", start)
                source = source[:start] + """    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    driver = webdriver.Chrome(options=options)
    try:
        driver.set_page_load_timeout(TIMEOUT)
        driver.get(url)
        return driver.find_element("css selector", "body").text
    finally:
        driver.quit()
""" + source[end:]
            else:
                files["script/das_common.py"] = (TEMPLATES.parents[1] / "das_common.py").read_text(encoding="utf-8")
        source = source.replace("TIMEOUT = 20", f"TIMEOUT = {spec['timeout']}")
        source = source.replace("ATTEMPTS = 2", f"ATTEMPTS = {1 + spec['retry']}")
        source = source.replace('ENCODING = "utf-8-sig"', f"ENCODING = {spec['encoding']!r}")
        path = f"script/{prefix}_{name}.py"
        compile(source, path, "exec")
        files[path] = source
    files["url/config.json"] = json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False)
    common = ", ".join(config["common_params"]) or "없음"
    text = ""
    if spec["kind"] in ("collect", "both"):
        text += f"입수 방식: {'독립 Chrome Selenium' if standalone else STYLE_LABEL[style]}\n{reason}\n"
        if note := learned_period_note(question, projects or []):
            text += note + "\n"
    runtime = "실행 PC에는 Python과 requests가 필요합니다."
    if spec["kind"] in ("collect", "both") and style == "html":
        runtime = "실행 PC에는 Python, requests, beautifulsoup4가 필요합니다."
    elif spec["kind"] in ("collect", "both") and style == "selenium":
        runtime = ("Chrome과 selenium이 필요합니다." if standalone else
                   "script/das_common.py가 포함됩니다. Chrome 및 selenium, pandas, Pillow, webdriver-manager, tqdm, psutil을 준비하세요.")
        runtime += " 브라우저는 자동으로 열지 않았습니다."
    if style == "selenium" and spec["kind"] in ("collect","both"):
        runtime += " 기본 템플릿은 본문 텍스트를 수집합니다. 버튼·입력·캡처는 Selenium 작업 설계에서 지정하세요."
    if "script/das_common.py" in files:
        files["script/das_common.py"] = files.pop("script/das_common.py")
    text += (f"{agency} · {name} | 대상 {len(config['targets'])}개 · 공통 파라미터: {common}\n"
            f"대기 {spec['timeout']}초 · GET 재시도 {spec['retry']}회 · CSV {spec['encoding']}\n"
            f"문법 검사를 통과했습니다. API는 호출하지 않았습니다. {runtime}\n"
            "parsed/meta의 cordless.csv, category.csv, datasturict.csv는 기존 파일을 유지하고 새로 만들지 않습니다.")
    if any("example.invalid" in t["url"] for t in config["targets"]):
        text += "\n예시 주소입니다. 실행 전 config.json의 url을 교체하세요."
    if save:
        text += f"\n저장 위치: {save_files(output, agency, files)}"
    else:
        text += "\n미리보기입니다. 저장하려면 ‘파일로 저장해줘’라고 입력하세요."
    return {"text": text, "files": files, "draft": spec, "focus": None}


def save_files(output, agency, files):
    """Create the agency layout without following links or replacing files."""
    output = Path(output)
    if linked(output):
        raise ValueError("출력 폴더에 링크를 사용할 수 없습니다.")
    output.mkdir(parents=True, exist_ok=True)
    root = output.resolve()
    dest = root / agency
    if dest.is_symlink() or not dest.is_relative_to(root):
        raise ValueError("저장 경로를 확인하세요.")
    planned = []
    for rel, content in files.items():
        path = (dest / rel).resolve()
        if (rel == "script/das_common.py" and not linked(dest / "script")
                and not linked(dest / rel) and path.is_relative_to(dest) and path.is_file()
                and path.read_bytes() == content.encode("utf-8")):
            continue
        if not path.is_relative_to(dest) or path.exists() or path.is_symlink():
            raise ValueError(f"이미 있는 파일은 덮어쓰지 않습니다: {rel}")
        planned.append((path, content))
    dest.mkdir(mode=0o700, exist_ok=True)
    os.chmod(dest, 0o700)
    for folder in ("script", "url", "crawled", "parsed/meta"):
        folder_path = dest / folder
        folder_path.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(folder_path, 0o700)
        if linked(folder_path) or not folder_path.resolve().is_relative_to(dest):
            raise ValueError("저장 경로를 확인하세요.")
    for path, content in planned:
        exclusive_write(path, content.replace("\r\n", "\n"))
    return dest
