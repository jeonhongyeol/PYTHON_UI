"""Pick one engine. Model weights are not loaded here."""
from engine.memory_manager import fits
from engine.model_profiles import defaults
from engine.task_classifier import classify

ORDER = ["lfm3-1.7b", "granite-4.2-3b", "phi4-mini"]


def route(question, code="", symbols=0, mode="auto", manual="", installed=(), available=None, cpu=None,
          loaded="", keep=False, history=None, tie_break=None):
    info = classify(question, code, symbols)
    profiles = {row["id"]: row for row in defaults()}
    installed = set(installed)
    reasons = []
    level = info["level"]
    if info["ambiguous"]:
        reasons.append("규칙만으로 요청이 갈리지 않아 경량 모델 분류가 필요합니다.")
        if tie_break:
            level = tie_break(question)
            reasons.append("경량 분류 결과를 반영했습니다.")
        elif "lfm3-1.7b" in installed and fits(available, profiles["lfm3-1.7b"]["bytes"]):
            level = max(level, 1)
            reasons.append("경량 분류기를 실행하지 않아 LFM3 단계를 사용합니다.")
        else:
            level = 0
            reasons.append("경량 모델이 없거나 메모리가 부족해 규칙 엔진으로 남깁니다.")
    elif info["clear_plan"]:
        reasons.append("요청이 규칙 엔진의 확정 계획과 맞습니다.")
    if mode == "memory":
        level = 0 if info["task"] == "plan" else min(level, 1)
        reasons.append("메모리 절약 모드입니다.")
    elif mode == "speed":
        level = min(level, 1)
        reasons.append("속도 우선이라 1.7B 이하만 봅니다.")
    elif mode == "accuracy" and not info["clear_plan"]:
        level = max(level, 3)
        reasons.append("정확도 우선이라 가능한 가장 큰 모델을 봅니다.")
    elif mode == "manual" and manual in profiles:
        level = profiles[manual]["level"]
        reasons.append("수동으로 고른 모델입니다.")
    if cpu is not None and cpu >= 90 and level > 1:
        level -= 1
        reasons.append("CPU 사용률이 높아 한 단계 낮춥니다.")
    if available is None:
        level = 0
        reasons.append("메모리를 측정할 수 없어 규칙 엔진을 사용합니다.")
    choice = _materialize(level, profiles, installed, available, reasons)
    remembered = None if not history else history(info["task"])
    if mode == "auto" and choice["level"] > 0 and remembered in installed and remembered in profiles:
        if fits(available, profiles[remembered]["bytes"]) and profiles[remembered]["level"] <= choice["level"]:
            choice = {"level": profiles[remembered]["level"], "id": remembered}
            reasons.append("같은 업무의 누적 성공률이 더 나아 그 모델로 조정했습니다.")
    if keep and loaded in profiles and fits(available, profiles[loaded]["bytes"]):
        if profiles[loaded]["level"] >= choice["level"] and choice["level"] > 0:
            reasons.append("연속 대화라 이미 올라온 모델을 유지합니다.")
            choice = {"level": profiles[loaded]["level"], "id": loaded}
    if loaded and choice["id"] != loaded:
        reasons.append("모델을 바꾸면 기존 프로세스를 먼저 종료합니다.")
    elif loaded and choice["id"] == loaded:
        reasons.append("이미 올라온 모델과 같아 교체하지 않습니다.")
    return {"mode": mode, "task": info["task"], "ambiguous": info["ambiguous"], "expected_tokens": info["expected_tokens"],
            "lines": info["lines"], "choice": choice["id"], "level": choice["level"], "reasons": reasons,
            "source": "rule" if choice["id"] == "rule" else "router"}


def _materialize(level, profiles, installed, available, reasons):
    if level <= 0:
        return {"level": 0, "id": "rule"}
    for candidate in reversed(ORDER[:level]):
        row = profiles[candidate]
        if candidate not in installed:
            reasons.append(f"{row['name']} 파일이 없습니다.")
            continue
        if not fits(available, row["bytes"]):
            reasons.append(f"{row['name']}을 올리면 여유 3GiB를 지키기 어렵습니다.")
            continue
        return {"level": row["level"], "id": candidate}
    reasons.append("올릴 수 있는 모델이 없어 규칙 엔진을 사용합니다.")
    return {"level": 0, "id": "rule"}
