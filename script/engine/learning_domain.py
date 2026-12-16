"""Learning domain boundary. Chat may read code, code never reads business guides."""
from pathlib import PurePosixPath

def domain(path):
    p = PurePosixPath(str(path or "").replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        return "OTHER"
    top = p.parts[0].casefold() if p.parts else ""
    if top == "dl":
        return "DL"
    if top in {"site_guide", "checklist"}:
        return "CHATBOT"
    if top in {"python_ai", "python_ui"}:
        return "OTHER"
    return "CODE"

def code_reference(path):
    return domain(path) == "CODE"
