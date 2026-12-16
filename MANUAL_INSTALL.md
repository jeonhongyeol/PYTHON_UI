# Windows 수동 다운로드 및 오프라인 설치

인증서 오류 (curl 35, CRYPT_E_NO_REVOCATION_CHECK 등)로 자동 다운로드가 실패할 때 사용합니다. 인증서 검증을 끄지 않습니다. 회사 PC에서는 승인된 다운로드 및 파일 반입 절차를 따르세요.

## 1. 파일 다운로드

브라우저로 다음 파일을 다운로드하고 이름을 변경하지 않은 채 Windows Downloads 폴더에 보관하세요.

- [Windows x64 CPU llama.cpp ZIP (27,351,433 bytes)](https://github.com/ggml-org/llama.cpp/releases/download/b13358/llama-b13358-bin-win-cpu-x64.zip)
- [Phi-4-mini Q4_K_M GGUF (2,491,874,688 bytes)](https://huggingface.co/bartowski/microsoft_Phi-4-mini-instruct-GGUF/resolve/7ff82c2aaa4dde30121698a973765f39be5288c0/microsoft_Phi-4-mini-instruct-Q4_K_M.gguf)

이미 정상 설치된 실행 엔진은 재사용할 수 있습니다. 기본 single 모드에서는 Phi-4-mini만 필요합니다.

## 2. 설치 및 실행

기존 PyNote 창을 Ctrl+C로 종료한 후 Anaconda Prompt에서 업데이트된 저장소의 폴더로 이동합니다.

```cmd
cd /d D:\das\PYTHON_UI
python manual_install.py --start
```

기본 다운로드 경로는 Python의 Path.home()/Downloads입니다. 파일 탐색기의 다운로드 폴더가 다른 위치라면 직접 지정하세요.

```cmd
python manual_install.py --downloads "D:\Downloads" --start
```

스크립트는 파일 크기와 SHA-256을 검사하고, 필요한 경우 다운로드 파일을 복사해 다음 위치에 설치합니다.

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
