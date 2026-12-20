"""Default local models and extra registrations. URLs are built only from an allowlisted repository id."""
import re
from pathlib import Path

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
    {"id": "phi4-mini", "level": 3, "name": "Microsoft Phi-4-mini 3.8B", "quant": "Q4_K_M",
     "repo": "bartowski/microsoft_Phi-4-mini-instruct-GGUF", "filename": "microsoft_Phi-4-mini-instruct-Q4_K_M.gguf",
     "sha256": "01999f17c39cc3074afae5e9c539bc82d45f2dd7faa3917c66cbef76fce8c0c2", "bytes": 2491874688,
     "license": "MIT", "license_note": "Microsoft 원본은 MIT이며 GGUF는 bartowski 변환본입니다. Ollama 태그는 phi4-mini입니다.",
     "official": False, "architecture": "phi3",
     "llama": "Phi-4-mini를 지원하는 최신 llama.cpp를 사용하세요."},

]


QWEN35_ID = "qwen3.5-9b"
QWEN35_REVISION = "3885219b6810b007914f3a7950a8d1b469d598a5"
QWEN35 = {
    "id": QWEN35_ID, "level": 3, "name": "Qwen3.5 9B",
    "quant": "Q4_K_M", "repo": "unsloth/Qwen3.5-9B-GGUF",
    "filename": "Qwen3.5-9B-Q4_K_M.gguf",
    "sha256": "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
    "bytes": 5680522464, "license": "Apache-2.0",
    "license_note": "Unsloth GGUF · 로컬 CPU 전용",
    "official": False, "architecture": "qwen35",
    "llama": "Windows CPU llama.cpp · KV 양자화 기본 해제",
}

QWEN_ID = "qwen2.5-coder-7b"
QWEN_REVISION = "3b5304b3e9b8db006098e4c7e52a739eb0e58ac9"
QWEN = {
    "id": QWEN_ID, "level": 3, "name": "Qwen2.5-Coder 7B Instruct",
    "quant": "Q4_K_M", "repo": "bartowski/Qwen2.5-Coder-7B-Instruct-GGUF",
    "filename": "Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf",
    "sha256": "1664fccab734674a50763490a8c6931b70e3f2f8ec10031b54806d30e5f956b6",
    "bytes": 4683074336, "license": "Apache-2.0",
    "license_note": "선택 설치 · 로컬 GGUF 변환본 · 외부 AI API 사용 금지",
    "official": False, "architecture": "qwen2",
    "llama": "기존 Windows CPU llama.cpp로 실행합니다. RAM 여유를 확인하세요.",
}


QWEN4B_ID = "qwen3-4b-instruct-2507"
QWEN4B_REVISION = "a06e946bb6b655725eafa393f4a9745d460374c9"
QWEN4B = {
    "id": QWEN4B_ID, "level": 3, "name": "Qwen3-4B-Instruct-2507 Q4_K_M",
    "quant": "Q4_K_M", "repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
    "filename": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    "sha256": "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
    "bytes": 2497281120, "license": "Apache-2.0",
    "license_note": "선택 설치 · Unsloth GGUF 변환본",
    "official": False, "architecture": "qwen3",
    "llama": "로컬 llama.cpp로 실행합니다.",
}


QWEN6_ID = "qwen3-4b-instruct-2507-q6-k"
QWEN6 = {
    **QWEN4B, "id": QWEN6_ID, "name": "Qwen3-4B-Instruct-2507 Q6_K",
    "quant": "Q6_K", "filename": "Qwen3-4B-Instruct-2507-Q6_K.gguf",
    "sha256": "cd7b21b38b3e71400587c184b6a9b04d3beb4d13fdae6464d4075dee4f1bc5ad",
    "bytes": 3306261600,
}


GRANITE_8B_ID = "granite-4.2-8b"
GRANITE_8B_REVISION = "93f3f6a8938ee922b784cf4e5b4203cd3428df8f"
GRANITE_8B = {
    "id": GRANITE_8B_ID, "level": 3, "name": "IBM Granite 4.2 8B",
    "quant": "Q4_K_M", "repo": "ibm-granite/granite-4.2-8b-GGUF",
    "filename": "granite-4.2-8b-Q4_K_M.gguf",
    "sha256": "16a9369d0805f80b7377d25d87f937a90c05dc04ad79173a52001e42c9aab311",
    "bytes": 5347917952, "license": "Apache-2.0",
    "license_note": "IBM 공식 GGUF · 선택 설치 · 오프라인 실행",
    "official": True, "architecture": "granite",
    "llama": "Granite 4.2 지원 llama.cpp 필요. 기존 번들에서 실제 로딩을 확인하세요.",
}


MINISTRAL_ID = "ministral-3-8b"
MINISTRAL_REVISION = "65457cc28fafb2210c8fb885a068b107e8d7fab3"
MINISTRAL = {
    "id": MINISTRAL_ID, "level": 3, "name": "Ministral 3 8B Instruct",
    "quant": "Q4_K_M", "repo": "mistralai/Ministral-3-8B-Instruct-2512-GGUF",
    "filename": "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf",
    "sha256": "33e7a72cf5e6e2cfc2f2847075acc013d68bba023e35310cef86b5cf8fdca761",
    "bytes": 5198911904, "license": "Apache-2.0",
    "license_note": "Mistral AI 공식 GGUF · 텍스트 전용 오프라인 실행",
    "official": True, "architecture": "mistral3",
    "llama": "Ministral 3 지원 llama.cpp 필요. 실제 로딩을 확인하세요.",
}


PERFORMANCE_IDS = {"phi4-mini", QWEN35_ID, QWEN4B_ID, QWEN6_ID}
_ARTICLE = re.compile(
    r'<article data-file="([^"]+)" data-bytes="(\d+)"><strong class="badge">[^<]*</strong>'
)


def installed_file(folder, filename, size):
    path = Path(folder) / filename
    try:
        return path.is_file() and not path.is_symlink() and path.stat().st_size == size
    except OSError:
        return False


def download_catalog(folder):
    rows = []
    for row in defaults() + optional():
        rows.append({
            "id": row["id"],
            "name": row["name"],
            "filename": row["filename"],
            "bytes": row["bytes"],
            "installed": installed_file(folder, row["filename"], row["bytes"]),
            "download_url": row["url"] if row["id"] in (QWEN4B_ID, QWEN6_ID) else "",
            "in_settings": row["id"] in PERFORMANCE_IDS,
        })
    return rows


def annotate_download_html(html, folder):
    def repl(match):
        filename, size = match.group(1), int(match.group(2))
        installed = installed_file(folder, filename, size)
        label = "설치됨" if installed else "미설치"
        kind = "installed" if installed else "missing"
        return (
            f'<article class="{kind}" data-file="{filename}" data-bytes="{size}">'
            f'<strong class="badge">{label}</strong>'
        )
    return _ARTICLE.sub(repl, html)


def optional():
    rows = []
    for profile, revision in ((QWEN35, QWEN35_REVISION), (QWEN, QWEN_REVISION), (QWEN6, QWEN4B_REVISION), (QWEN4B, QWEN4B_REVISION), (GRANITE_8B, GRANITE_8B_REVISION), (MINISTRAL, MINISTRAL_REVISION)):
        row = catalog_entry(profile)
        rows.append({**row, "url": row["url"].replace("/resolve/main/", f"/resolve/{revision}/")})
    return rows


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
    if profile_id in {row["id"] for row in DEFAULTS + [QWEN35, QWEN, GRANITE_8B, MINISTRAL]}:
        raise ValueError("기본 모델 아이디는 바꿀 수 없습니다.")
    if not isinstance(level, int) or not 1 <= level <= 3:
        raise ValueError("추가 모델 단계는 1~3입니다.")
    return catalog_entry({"id": profile_id, "level": level, "name": name, "quant": "custom", "repo": repo,
                          "filename": filename, "sha256": sha256, "bytes": size, "license": "사용자 확인",
                          "license_note": "추가 모델은 등록 전에 라이선스를 직접 확인해야 합니다.", "official": False,
                          "architecture": architecture, "llama": "추가 모델의 llama.cpp 지원은 헤더와 실행 파일로 다시 확인합니다."})
