"""Folder roles under D:\\das. This reads names already indexed, not the network."""
import re

ROLES = {
    "combined": "입수·파싱 통합",
    "collect": "입수",
    "parse": "파싱",
    "project": "프로젝트",
    "verify": "검증 재입수",
    "selenium": "셀레늄 검증 재입수",
}


def classify_projects(records):
    """Group indexed files into agency projects and VALID verification projects."""
    groups = {}
    for record in records:
        name, _family, mode, uses_common = record[:4]
        facts = record[4] if len(record) > 4 else {}
        parts = [part for part in name.split("/") if part and part not in {".", ".."}]
        if len(parts) < 2:
            continue
        head = parts[0].casefold()
        if head in {"python_ai", "craweld", "allama"}:
            continue
        if head == "valid":
            if len(parts) < 2 or "." in parts[1]:
                continue
            key = f"VALID/{parts[1]}"
        else:
            key = parts[0]
        item = groups.setdefault(key, {"files": 0, "c30": 0, "p30": 0, "common": False,
                                       "selenium": False, "styles": [], "c30_styles": [],
                                       "periods": [], "c30_periods": []})
        item["files"] += 1
        filename = parts[-1].upper()
        if filename.startswith("C30_"):
            item["c30"] += 1
        if filename.startswith("P30_"):
            item["p30"] += 1
        if uses_common or parts[-1].casefold() == "das_common.py":
            item["common"] = True
        if "selenium" in str(mode).casefold():
            item["selenium"] = True
        style = facts.get("style") or ""
        if style:
            item["styles"].append(style)
            if filename.startswith("C30_"):
                item["c30_styles"].append(style)
        for period in facts.get("periods") or []:
            noted = {"file": name, "line": period["line"], "text": period["text"], "label": period["label"]}
            if filename.startswith("C30_"):
                item["c30_periods"].append(noted)
            else:
                item["periods"].append(noted)
    projects = []
    for key in sorted(groups):
        info = groups[key]
        verification = key.startswith("VALID/")
        agency = key.split("/", 1)[1] if verification else key
        if verification and (agency.casefold() == "asil" or info["common"] or info["selenium"]):
            role = ROLES["selenium"]
        elif verification:
            role = ROLES["verify"]
        elif agency.casefold() == "asil" or (info["c30"] and info["p30"]):
            role = ROLES["combined"]
        elif info["c30"]:
            role = ROLES["collect"]
        elif info["p30"]:
            role = ROLES["parse"]
        else:
            role = ROLES["project"]
        pair = agency if verification and agency in groups else ""
        styles = info["c30_styles"] or info["styles"]
        if verification:
            style = "selenium"
        elif styles:
            counts = {name: styles.count(name) for name in styles}
            best = max(counts.values())
            winners = [name for name, count in counts.items() if count == best]
            style = "api" if "api" in winners else winners[0]
        else:
            style = ""
        periods = (info["c30_periods"] or info["periods"])[:6]
        projects.append({"name": key, "role": role, "files": info["files"], "c30": info["c30"],
                         "p30": info["p30"], "common": info["common"] or info["selenium"], "pair": pair,
                         "style": style, "periods": periods})
    return projects[:400]


def explain_projects(stats, question):
    compact = re.sub(r"\s+", "", question.casefold())
    named = re.search(r"asil|valid", compact)
    structure = re.search(r"프로젝트구조|폴더구조|어떤프로젝트", compact)
    compare = "비교" in compact and bool(named or "프로젝트" in compact or "검증" in compact)
    verify = "검증" in compact and bool(named or "프로젝트" in compact)
    if re.search(r"수집기간|입수기간|기간은|시작일|종료일", compact):
        return None
    if not (named or structure or compare or verify):
        return None
    if re.search(r"함수|메서드|호출|어디서|정의|사용처", compact) and not re.search(r"프로젝트|구조|비교|폴더", compact):
        return None
    projects = stats.get("projects") or []
    if not projects:
        return "아직 프로젝트 구조가 없습니다. 폴더 학습에서 학습하기를 눌러 주세요."
    primary = [item for item in projects if not item["name"].startswith("VALID/")]
    checks = [item for item in projects if item["name"].startswith("VALID/")]
    lines = [
        f"상위 프로젝트 {len(primary)}개, VALID 검증 프로젝트 {len(checks)}개입니다.",
        "D:\\das 바로 아래 폴더는 각각 하나의 프로젝트입니다. VALID 하위 기관은 각각 검증 프로젝트이며, Chrome Selenium 입수는 기본으로 das_common.py를 사용합니다.",
        "ASIL은 입수 프로그램과 파싱 프로그램이 함께 있는 하나의 프로젝트입니다.",
        "VALID\\ASIL은 das_common.py를 쓰는 셀레늄으로 같은 대상을 한 번 더 입수해, 본 ASIL 결과와 비교하고 오류를 확인하는 프로젝트입니다.",
        "학습은 코드를 실행하거나 두 결과를 수치로 대조하지 않습니다.",
    ]
    focus = "valid/asil" if "valid" in compact and "asil" in compact else "asil" if "asil" in compact else ""
    shown = [item for item in projects if focus and focus in item["name"].casefold()] or projects[:12]
    for item in shown:
        pair = f" · 비교 대상 {item['pair']}" if item["pair"] else ""
        common = " · das_common" if item["common"] else ""
        lines.append(f"• {item['name']} · {item['role']} · 파일 {item['files']} · C30 {item['c30']} · P30 {item['p30']}{common}{pair}")
    if len(projects) > len(shown):
        lines.append(f"외 {len(projects) - len(shown)}개 프로젝트가 더 있습니다.")
    return "\n".join(lines)
