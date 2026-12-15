"""Default local models and extra registrations. URLs are built only from an allowlisted repository id."""
import re

REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FILE = re.compile(r"^[A-Za-z0-9_.-]+\.gguf$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")

DEFAULTS = [
    {"id": "lfm3-1.7b", "level": 1, "name": "LiquidAI LFM3 1.7B", "quant": "Q4_K_M",
     "repo": "LiquidAI/LFM3-1.7B-GGUF", "filename": "LFM3-1.7B-Q4_K_M.gguf",
     "sha256": "3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4", "bytes": 1099627808,
     "license": "LFM Open License v1.0", "license_note": "연 매출 1천만 달러 이상이면 상업적 사용 조건이 다릅니다.",
     "official": True, "architecture": "lfm3",
     "llama": "llama.cpp b11960(v0.8.0) 이상이 lfm3를 지원합니다. 이 PC의 바이너리는 따로 확인합니다."},
    {"id": "granite-4.2-3b", "level": 2, "name": "IBM Granite 4.2 3B", "quant": "Q4_K_M",
     "repo": "ibm-granite/granite-4.2-3b-GGUF", "filename": "granite-4.2-3b-Q4_K_M.gguf",
     "sha256": "e0406663965846ae22a403456eb826ccce5f450840491f71952f18a7cb78e7d5", "bytes": 2244011552,
     "license": "Apache-2.0", "license_note": "ibm-granite 공식 GGUF입니다.",
     "official": True, "architecture": "granite",
     "llama": "architecture는 granite이고, 이 양자화는 llama.cpp b10603 기준으로 배포되었습니다."},
    {"id": "qwen35-4b", "level": 3, "name": "Qwen3.5 4B", "quant": "Q4_K_M",
     "repo": "unsloth/Qwen3.5-4B-GGUF", "filename": "Qwen3.5-4B-Q4_K_M.gguf",
     "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4", "bytes": 2740937888,
     "license": "Apache-2.0",
     "license_note": "가중치 라이선스는 Qwen/Qwen3.5-4B의 Apache-2.0입니다. Qwen 저장소에는 GGUF가 없어 unsloth 변환 파일을 사용합니다.",
     "official": False, "architecture": "qwen35",
     "llama": "파일 헤더의 architecture는 qwen35입니다. Qwen3.5 GGUF를 읽는 llama.cpp가 필요합니다."},
]


def catalog_entry(row):
    if not REPO.fullmatch(row["repo"]) or not FILE.fullmatch(row["filename"]) or not DIGEST.fullmatch(row["sha256"]):
        raise ValueError("저장소, 파일명, SHA256을 확인하세요.")
    if not isinstance(row["bytes"], int) or row["bytes"] < 32:
        raise ValueError("파일 크기가 없습니다.")
    url = f"https://huggingface.co/{row['repo']}/resolve/main/{row['filename']}"
    return {**row, "url": url}


def defaults():
    return [catalog_entry(row) for row in DEFAULTS]


def extra(profile_id, name, repo, filename, sha256, size, architecture, level):
    if not re.fullmatch(r"[a-z0-9.-]{3,40}", profile_id):
        raise ValueError("추가 모델 아이디를 확인하세요.")
    if profile_id in {row["id"] for row in DEFAULTS}:
        raise ValueError("기본 모델 아이디는 바꿀 수 없습니다.")
    if not isinstance(level, int) or not 1 <= level <= 3:
        raise ValueError("추가 모델 단계는 1~3입니다.")
    return catalog_entry({"id": profile_id, "level": level, "name": name, "quant": "custom", "repo": repo,
                          "filename": filename, "sha256": sha256, "bytes": size, "license": "사용자 확인",
                          "license_note": "추가 모델은 등록 전에 라이선스를 직접 확인해야 합니다.", "official": False,
                          "architecture": architecture, "llama": "추가 모델의 llama.cpp 지원은 헤더와 실행 파일로 다시 확인합니다."})
