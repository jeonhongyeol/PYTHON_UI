# 개발 기록

예제와 합성 코드만 사용합니다. 실제 `/das` 업무 파일은 읽지 않습니다.

## 2026-12-15 13:13 UTC · 색인 이름 조회

함수·클래스·호출 이름을 별도 표에 두고, `정의`/`호출` 검색은 그 표만 본다. 다시 색인할 때는 파일 정보를 한 번에 읽고, 자동완성은 같은 파일을 한 번만 파싱한다. 이름 문자열은 도우미 안에서 한 번만 보관한다.

실측: `PYTHONPATH=script .venv/bin/python script/benchmark.py --files 400 --repeats 8` → 첫 색인 258.62ms, 다시 색인 32.86ms, 자동완성 p95 0.069ms, 질문 p95 6.436ms, 검색 p95 0.693ms, 최대 RSS 30308KiB. 같은 400파일을 20회 반복하면 검색 p95 0.302ms, 질문 p95 0.557ms, 자동완성 p95 0.045ms. `--files 2000 --repeats 8` → 첫 색인 1613.76ms, 다시 색인 156.32ms, 자동완성 p95 0.081ms, 질문 p95 6.611ms, 검색 p95 1.194ms, 최대 RSS 39928KiB. `.venv/bin/python -m unittest discover -s tests` → 114개 통과, 2개 생략, 3.883초.

## 2026-12-15 12:56 UTC · 조회·삭제 SQL

질문으로 SELECT와 WHERE가 있는 DELETE만 작성한다. 쿼리는 실행하지 않는다. JOIN, 집계, UPDATE, INSERT, DROP과 WHERE 없는 DELETE는 거절한다.

## 2026-12-15 12:50 UTC · 크롤링 범위

답변·작성 안내는 수집, 파싱, CSV·JSON 저장, 타임아웃, 재시도, das_common 셀레늄으로 한정한다. 그 밖 개발 요청은 범위를 알리고 끝낸다.

## 2026-12-15 12:45 UTC · 실사용 자체 모듈

`runtime.py`는 오프라인·용량·경로 점검, `error_lab.py`는 Traceback·문법·코드 설명을 처리한다. 점검 버튼과 상태 표시에 연결했다. 프로그램 본체는 GGUF 없이 200MB 이하를 목표로 한다.

실측: `.venv/bin/python -m unittest tests.test_runtime tests.test_tree -q` 통과. 저장소 `script+web` 용량은 `runtime.snapshot`으로 확인한다.

## 2026-12-15 12:26 UTC · 가벼운 편집 단축키

Ctrl+P는 경로 목록에서 파일을 연다. Ctrl+F는 연 파일만 찾고, Ctrl+Shift+F는 Python 파일에서 40건까지만 찾고 본문은 보관하지 않는다. Ctrl+L은 연 파일과 선택 줄을 채팅에 붙인다. Ctrl+K는 수정안과 diff를 만든다. 최근 탭은 여섯 개다.

## 2026-12-15 12:19 UTC · 편집과 적용

코드 창에서 고치고 저장한다. 채팅은 `@파일` 또는 끌어다 놓은 파일만 첨부한다. 수정안은 diff로 보여 주고 적용하면 그 파일에 저장한다. 96KB를 넘는 파일은 덮어쓰지 않는다.

## 2026-12-15 12:13 UTC · 색인 재사용

크기와 수정 시각이 같은 파일은 다시 읽지 않는다. 문법 오류 파일은 매번 다시 본다. `Model` 폴더는 색인에서 빠진다. 자동완성은 정렬된 이름에서 앞글자로 찾는다.

실측: `PYTHONPATH=script .venv/bin/python script/benchmark.py --files 400 --repeats 8` → 첫 색인 238.04ms, 다시 색인 30.62ms, 자동완성 p95 0.071ms, 질문 p95 3.301ms, 검색 p95 4.275ms, 최대 RSS 30248KiB. `.venv/bin/python -m unittest discover -s tests` → 100개 통과, 2개 생략, 3.760초.

## 2026-12-15 11:10 UTC · 별칭과 인자

함수 안의 `import httpx as req`가 파일 위 `import requests as req`까지 덮어, 앞선 `req.get`도 `httpx.get`으로 집계되던 문제를 고쳤습니다. 별칭은 그 함수 안에서만 적용되고, 같은 이름에 다시 값을 넣거나 인자로 받으면 그 다음 호출은 더 이상 그 import로 보지 않습니다. `load(code, /, *, category)`는 위치 전용과 키워드 전용을 함께 보여 줍니다.

실측: `.venv/bin/python -m unittest discover -s tests` → 96개 통과, 2개 생략, 3.667초. 생략은 기존 Chrome 계열입니다.

## 2026-12-15 11:17 UTC · SITE_GUIDE 배치

윈도우와 리눅스가 같은 상대 경로를 씁니다. 모델은 `SITE_GUIDE/script/AI/Model`, 페이지는 `SITE_GUIDE/web/AI`입니다. 페이지는 `config.js`의 `PYNOTE_API` 뒤로 `/api/`를 호출합니다. 경량 받기는 LFM3 1.7B입니다. 수 GB 파일은 이 환경에서 받지 않았습니다.

실측: `.venv/bin/python -m unittest discover -s tests` → 98개 통과, 2개 생략, 3.624초. `127.0.0.1:8741` 응답에서 모델 경로는 `SITE_GUIDE/script/AI/Model`, 웹 경로는 `SITE_GUIDE/web/AI`, 경량 id는 `lfm3-1.7b`였다. 브라우저 클릭 확인은 브라우저 에이전트가 시작되지 않아 수행하지 못했다.

## 2026-12-15 11:23 UTC · 자동 시작

시작 스크립트만으로 페이지 배치와 경량 모델 받기가 이어진다. 페이지는 `127.0.0.1:8731`로만 API를 호출한다. `site-guide-api`, Docker, 포트 8002는 호출하지 않는다. Apache 설정 파일을 두지 않는다.

실측: 같은 테스트 명령 → 98개 통과, 2개 생략, 3.794초. `127.0.0.1:8743/config.js`는 `http://127.0.0.1:8743`만 가리켰고, 상태 응답의 `app`은 `pynote`였다. 자동 받기는 이 확인에서 끄고 측정했다.

## 2026-12-15 11:35 UTC · 로컬 PYTHON_AI

리눅스 서버 배치를 빼겠습니다. 실행 폴더는 `D:\das\PYTHON_AI`입니다. 파이썬은 `script`, 모델은 `Model`입니다.

실측: `.venv/bin/python -m unittest discover -s tests` → 98개 통과, 2개 생략, 3.704초. `127.0.0.1:8745` 카탈로그의 모델 폴더는 `Model`, 웹 폴더는 `web`로 끝났다.

## 2026-12-15 11:47 UTC · 세 칸 화면

디렉터리, 코드 뷰어, 채팅을 한 화면에 두었다. 트리는 프로젝트 루트의 Python 파일이고 숨김 경로와 링크는 빠진다.

실측: 같은 테스트 명령 → 99개 통과, 2개 생략, 3.711초. 예시 폴더에서 `C30_sales.py`를 열어 코드와 채팅이 같이 보였다.

## 2026-12-15 12:05 UTC · 실행 메모리

시작 시 학습, 모델 받기, 모델 상주를 하지 않는다. 디렉터리는 한 단계만 읽고 접으면 비운다. 코드 뷰어는 앞 96KB만 올린다. 모델을 직접 띄우면 컨텍스트 2048, GPU 계층 0, 30초 후 종료다. Python 프로세스 목표량은 512MB다.

## 2026-12-15 11:54 UTC · 칸 너비

디렉터리와 채팅 경계를 드래그하면 너비가 바뀐다. 코드는 줄마다 요소를 만들지 않고 텍스트 한 덩어리로 그린다. 예시에서 디렉터리는 268px에서 416px, 채팅은 360px에서 482px로 늘었다.
