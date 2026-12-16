# Windows 수동 다운로드 및 오프라인 설치

인증서 오류 (curl 35, CRYPT_E_NO_REVOCATION_CHECK 등)로 자동 다운로드가 실패할 때 사용합니다. 인증서 검증을 끄지 않습니다. 회사 PC에서는 승인된 다운로드 및 파일 반입 절차를 따르세요.

## 1. 파일 다운로드

PyNote가 실행 중이면 상단 **모델 다운로드** 버튼을 누르세요. 실행되지 않는 상태에서도 `Model/download.html`을 브라우저에서 직접 열 수 있습니다.

저장소의 [Model 폴더](Model/README.md)에서 링크를 열거나 아래 명령으로 파일 탐색기와 다운로드 안내 페이지를 열 수 있습니다.

```cmd
python manual_install.py --open
```

브라우저에서 다운로드 위치를 묻도록 설정하고 다음 파일을 이름 변경 없이 `PYTHON_UI/Model/`에 저장하세요. 페이지가 저장 위치를 강제하지는 않습니다.

- [Windows x64 CPU llama.cpp ZIP (27,351,433 bytes)](https://github.com/ggml-org/llama.cpp/releases/download/b13358/llama-b13358-bin-win-cpu-x64.zip)
- [Phi-4-mini Q4_K_M GGUF (2,491,874,688 bytes)](https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/7ff82c2aaa4dde30121698a973765f39be5288c0/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf)

이미 정상 설치된 실행 엔진은 재사용할 수 있습니다. 기본 single 모드에서는 Phi-4-mini만 필요합니다.

## 2. 설치 및 실행

기존 PyNote 창을 Ctrl+C로 종료한 후 저장소 루트의 `manual_install_windows.bat`를 더블클릭하거나 Anaconda Prompt에서 아래 명령을 실행합니다. 배치 파일은 기존 Python 환경을 찾아 Phi-4-mini 단독 모드로 검증·설치한 뒤 오프라인 실행합니다.

```cmd
cd /d D:\das\PYTHON_UI
python manual_install.py --start
```

기본 검색 위치는 `PYTHON_UI/Model/`이며, 일반 `Downloads` 폴더도 추가로 검색합니다. 다른 다운로드 폴더라면 직접 지정하세요.

```cmd
python manual_install.py --downloads "D:\Downloads" --start
```

스크립트는 파일 크기와 SHA-256을 검사합니다. Model에 직접 저장한 GGUF는 복사하지 않고 재사용하며, ZIP은 캐시로 복사해 자동 설치합니다. 최종 위치:

- Model/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf
- .pynote/llama-b13358.zip (런타임 자동 압축 해제)
- .pynote/mode (single 설정)

원본 다운로드 파일은 보존합니다. 정상적인 기존 파일을 재사용하며, 교체할 파일은 검증 후 기존 파일을 백업합니다. 모델 설치 자체는 인터넷을 사용하지 않습니다.

## 3. 전체 모델 설치 (선택)

```cmd
python manual_install.py --full --links
```

출력된 세 모델과 필요한 ZIP을 다운로드한 뒤:

```cmd
python manual_install.py --full --start
```

## 4. 이후 실행

```cmd
python autostart.py offline
```

기존 Python 환경의 편집기 의존성이 이미 정상 설치된 상태를 전제로 합니다. 누락된 의존성은 기존 오프라인 wheel 캐시가 있어야 복구됩니다. 모델 파일 크기나 해시가 다르면 올바른 파일을 다시 다운로드하세요. 실제 Windows에서 llama-server 실행 호환성도 확인해야 합니다. 인증서 오류가 브라우저에서도 발생하면 IT 담당자에게 문의하세요.


## 선택 설치: Qwen2.5-Coder 7B

[Model 다운로드 HTML](Model/download.html)에서 Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf (4,683,074,336 bytes, Apache-2.0, bartowski 변환본)를 내려받습니다. 기존 Phi와 함께 설치합니다. 파일을 Model 또는 Downloads에 두고 기존 PyNote를 종료한 후 다음을 실행하세요.

~~~cmd
python manual_install.py --qwen --start
~~~

또는 저장소 루트의 manual_install_qwen.bat를 더블클릭합니다. 고정 리비전 및 SHA-256을 검증합니다. Qwen은 기본 자동 다운로드 대상에 포함하지 않습니다. 채팅의 모델 선택에서 Qwen2.5-Coder 7B를 직접 선택합니다.

### 오프라인 작업 경계

- 설치 전 명시적인 브라우저 다운로드만 인터넷을 사용합니다. PyNote 작업 서버는 실행 모드와 무관하게 Python 소켓 연결 및 DNS 조회를 루프백 주소로 제한합니다. 기존 자동 다운로드 요청은 거부하며 HTML 안내 페이지로 연결합니다.
- 소유한 llama-server에 로컬 GGUF 경로, 127.0.0.1, 임시 API 키 및 --offline을 전달합니다. 프록시와 모델 다운로드 환경변수는 제거하고 로컬 AI HTTP 리다이렉트도 차단합니다. Qwen은 번들 llama-server에서만 실행하며 처음 로드하거나 파일이 변경되면 SHA-256을 확인합니다.
- 오프라인 상태에서는 실제 외부 API 호출이나 인터넷 샘플 수집도 차단됩니다. 생성한 코드는 자동 실행하지 않습니다.
- 이것은 앱 차원의 방어이며 OS 보안 경계와 동일하지 않습니다. 별도 Ollama 서비스, 네이티브 라이브러리, 브라우저, 다른 프로그램, Windows 자체 통신까지 차단하는 것은 아닙니다. 민감한 회사 자료는 IT 담당자가 Python 및 llama-server 프로세스의 비루프백 아웃바운드를 방화벽에서 제한하거나 네트워크가 분리된 환경에서 사용하도록 하세요. 시스템 방화벽은 자동 변경하지 않습니다.
- 메모리 부족 시 Qwen 시작을 보류합니다. 16GB RAM PC라도 실제 여유가 부족하면 사용할 수 없습니다. 4096 컨텍스트로 시작하고 AI 집중 설정에서도 시스템 최소 여유 보호는 유지합니다.


## 선택 설치: IBM Granite 4.2 8B

Model/download.html에서 IBM 공식 Q4_K_M GGUF (granite-4.2-8b-Q4_K_M.gguf, 5,347,917,952 bytes)를 Model 또는 Downloads 폴더에 저장하세요. 기존 PyNote를 종료하고 manual_install_granite8b.bat를 실행하거나 다음 명령을 실행합니다.

```cmd
python manual_install.py --granite8b --start
```

Qwen은 필요하지 않습니다. 기존 Phi와 정상 CPU 엔진을 재사용합니다. 고정 리비전 및 SHA-256을 검증하며, 채팅 모델에서 IBM Granite 4.2 8B를 직접 선택하세요. 컨텍스트 4096부터 시험합니다. 16GB RAM에서도 실제 여유 RAM 및 엔진 호환성에 따라 로딩이 실패할 수 있습니다. OS 방화벽을 자동 변경하지 않으며, 기존 오프라인 실행 및 메모리 보호 설정을 유지합니다.


## Gemma 4 12B — RAM 16GB 수동 테스트

**업무 코드 → GGUF 등록 · 모델 다운로드 및 비교**에서 등록한 뒤 **작업 화면 → 부가 옵션 → 다음 질문 모델 → 속도 검사** 순서로 확인하세요. [Unsloth 변환 파일 목록](https://huggingface.co/unsloth/gemma-4-12B-it-GGUF/tree/main)에서 텍스트용 단일 파일을 준비합니다. 16GB PC에서는 먼저 `gemma-4-12b-it-Q3_K_M.gguf`(5.69 GB)를 시험하고 여유가 있으면 `gemma-4-12b-it-Q4_K_M.gguf`(7.12 GB)를 비교합니다. 이 수치는 다운로드 크기입니다. 실제 실행 메모리는 더 필요합니다. 메타데이터에서 gemma4 및 12B를 확인할 수 없는 파일은 등록을 거부합니다.

12B 선택 시 기존 성능 설정을 임시로 대체하고 종료 후 복원합니다. 8 GiB가 보장되지 않습니다. 512 MiB는 비상 중지 기준이며 권장 여유량이 아닙니다. PyCharm을 닫고 속도 검사 중 작업 관리자의 사용 가능 메모리와 디스크 사용률을 확인하세요. 지속적인 디스크 과부하나 입력 지연이 있으면 중지하고 기본 모델로 돌아가세요.

- 다른 프로그램을 종료한 뒤 GGUF 등록에서 Google Gemma 4 12B를 선택합니다. [Q4_K_M GGUF 후보](https://huggingface.co/lmstudio-community/gemma-4-12B-it-GGUF)의 파일과 호환 llama-server를 수동으로 준비합니다. 자동 다운로드 대상이 아닙니다.
- 채팅에서 Gemma 4 12B를 선택하고 속도 검사를 실행합니다. CPU 1스레드, 컨텍스트 2048, batch 64, ubatch 32, thinking off, 낮은 프로세스 우선순위가 적용됩니다.
- 모델 파일은 최대 10GiB, 로드 전 예상 메모리 검사 유지, 12B 전용 앱 RSS 상한 해제. RAM 또는 측정 가능한 Windows 커밋 여유 512MiB 이하에서 자체 llama-server를 강제 종료합니다. 기존 저메모리 모드의 RAM 비상 기준도 512MiB로 높였습니다. 일반 프로파일의 별도 보호 한도는 유지합니다.
- 감시 루프 대기 250ms이며 실제 검사 간격은 측정 시간에 따라 달라집니다. 메모리 보호 종료 시 자동 재시도하지 않습니다. 수동 요청 종료 후 모델을 해제합니다. 16GB 실기기 구동 및 무응답 방지는 보장하지 않습니다.
