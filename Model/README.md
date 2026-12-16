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


## Gemma 4 12B — RAM 16GB 수동 테스트

- 다른 프로그램을 종료한 뒤 GGUF 등록에서 Google Gemma 4 12B를 선택합니다. [Q4_K_M GGUF 후보](https://huggingface.co/lmstudio-community/gemma-4-12B-it-GGUF)의 파일과 호환 llama-server를 수동으로 준비합니다. 자동 다운로드 대상이 아닙니다.
- 채팅에서 Gemma 4 12B를 선택하고 속도 검사를 실행합니다. CPU 1스레드, 컨텍스트 2048, batch 64, ubatch 32, thinking off, 낮은 프로세스 우선순위가 적용됩니다.
- 모델 파일은 최대 10GiB, 로드 전 예상 메모리 검사 유지, 12B 전용 앱 RSS 상한 해제. RAM 또는 측정 가능한 Windows 커밋 여유 512MiB 이하에서 자체 llama-server를 강제 종료합니다. 기존 저메모리 모드의 RAM 비상 기준도 512MiB로 높였습니다. 일반 프로파일의 별도 보호 한도는 유지합니다.
- 감시 루프 대기 250ms이며 실제 검사 간격은 측정 시간에 따라 달라집니다. 메모리 보호 종료 시 자동 재시도하지 않습니다. 수동 요청 종료 후 모델을 해제합니다. 16GB 실기기 구동 및 무응답 방지는 보장하지 않습니다.
