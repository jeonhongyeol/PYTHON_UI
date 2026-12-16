# Model 수동 다운로드

파일을 `PYTHON_UI/Model/` 폴더에 원래 이름으로 저장하세요. ZIP도 여기에 저장하면 설치 스크립트가 자동으로 처리합니다.

- [Windows CPU 실행 엔진 ZIP 다운로드](https://github.com/ggml-org/llama.cpp/releases/download/b13358/llama-b13358-bin-win-cpu-x64.zip) — `llama-b13358-bin-win-cpu-x64.zip` (27,351,433 bytes)
- [Phi-4-mini (기본 모델) 다운로드](https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/7ff82c2aaa4dde30121698a973765f39be5288c0/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf) — `microsoft_Phi-4-mini-instruct-Q4_K_M.gguf` (2,491,874,688 bytes)
- [LFM3 (전체 모드 선택) 다운로드](https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/cd0c74c575b5c416f3011b5b4c298077f26ca8c2/LFM3-1.7B-Q4_K_M.gguf) — `LFM3-1.7B-Q4_K_M.gguf` (1,099,627,808 bytes)
- [Granite (전체 모드 선택) 다운로드](https://huggingface.co/ibm-granite/granite-4.2-3b-GGUF/resolve/c40945d71cd90f249a56985e8155551a9188dc30/granite-4.2-3b-Q4_K_M.gguf) — `granite-4.2-3b-Q4_K_M.gguf` (2,244,011,552 bytes)

기본 모드는 Phi-4-mini만 사용하며 정상 엔진이 없다면 CPU ZIP도 필요합니다. 나머지 두 모델은 전체 모드용입니다.

저장소 루트에서:

```cmd
python manual_install.py --open
python manual_install.py --start
```

첫 명령은 로컬 다운로드 안내 페이지 및 Model 폴더를 열고, 두 번째 명령은 파일 검증 후 오프라인 설치 및 실행합니다. 다운로드 경로는 브라우저에서 직접 선택합니다. [전체 설명](../MANUAL_INSTALL.md)
