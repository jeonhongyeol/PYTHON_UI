# 업무 모듈 현황

Qwen3.5 9B는 autostart.py qwen35로 설치하고, Studio에서 GGUF 환경의 성능 설정을 분리하며, 모델별 캐시 설정은 SQLite에 보관합니다.

[kv_policy](KV_MEMORY.md)는 캐시 옵션, 로그 판독, 모델별 SQLite 저장과 비교를 담당합니다. Phi가 실행기 수명을 관리합니다.

기존 학습 데이터의 변경 파일 재분석, 전체 편집 및 버전 검사, HTTP 전달값 비교와 캐시 용량 제한을 추가했습니다. [검수 기록](RELEASE_REVIEW.md)

engine/edit_policy.py에서 Python 형식과 운영 규칙을 확인하고 engine/adaptive.py에서 세션 측정치로 추론 스레드 수를 조절합니다. 월별 GET·POST 예시는 engine/instant.py에서 생성합니다.

engine/request_style.py에서 HTTP 예시 호환성과 수정 전후 요청 구성을 검사합니다. engine/instant.py는 JSON 키·URL 파라미터 이름을 로컬에서 추출합니다.

기관별 코드 샘플 · app/body_samples.py에서 함수 내 반복 구조를 추출합니다. PY/VALID를 분리하고 기존 코드의 결과 변수와 인자 이름을 맞춥니다.

## 학습·수동 모델 상태

- 원본 학습과 코드 검색은 PY 및 VALID의 호출 근거를 사용한다. 가이드 폴더가 없어도 두 역할을 찾는다.
- 일반 챗봇에서 SITE_GUIDE 문서와 CHECKLIST 이미지를 조회한다. 이미지 문자 인식에는 별도 OCR 환경이 필요하다.
- 모델 프로필 8개 중 Gemma 4 E2B, E4B, 12B는 수동 사용이다. 12B는 CPU 1스레드, 컨텍스트 2048로 고정한다.
- FAQ 자동 생성과 DL 학습은 보류 상태다.

P1 20개와 P2 180개가 모두 engine.registry.run에 등록되어 있다. 아래 인자는 첫 데이터와 선택 인자를 합친 함수 원형이다. script 폴더를 Python 경로에 두고 호출한다. 파일과 DB 작업은 신뢰하는 Python 환경에서만 사용한다. HTTP 요청 모듈은 요청 구성과 응답 처리를 분리하며 실제 전송은 생성된 collect.py가 담당한다.

등록 ID 200개를 테스트에서 호출했다. 아래 표는 호출 가능 여부를 나타낸다. 각 모듈에 세 가지 독립 테스트가 있다는 뜻은 아니다.

|ID|단계|기능|호출 인자|구현 파일|
|---|---|---|---|---|
|REQ-01|P1|브라우저 bash cURL을 실행 없이 구조화|`(command)`|engine.p1|
|REQ-02|P2|URL에서 쿼리와 경로 분리|`(url)`|engine.requests_tools|
|REQ-03|P2|중복 쿼리 키 순서 보존|`(query)`|engine.requests_tools|
|REQ-04|P2|공개 헤더 허용 목록 선별|`(pairs)`|engine.requests_tools|
|REQ-05|P1|민감 쿼리와 헤더 마스킹|`(request)`|engine.p1|
|REQ-06|P2|JSON 본문 타입 유지|`(s, *, cls=None, object_hook=None, parse_float=None, parse_int=None, parse_constant=None, object_pairs_hook=None, **kw)`|json|
|REQ-07|P2|폼 필드 인코딩|`(fields)`|engine.requests_tools|
|REQ-08|P2|설정값을 환경변수 참조로 변환|`(name)`|engine.requests_tools|
|REQ-09|P2|세션 생성과 종료|`(headers=None)`|engine.requests_tools|
|REQ-10|P1|연결 및 읽기 시간 분리|`(connect, read)`|engine.p1|
|REQ-11|P1|GET 조회|`(url, params=None, timeout_pair=(3, 20))`|engine.p1|
|REQ-12|P2|JSON POST 요청|`(url, payload)`|engine.requests_tools|
|REQ-13|P2|폼 POST 요청|`(url, fields)`|engine.requests_tools|
|REQ-14|P1|상태 코드 오류 처리|`(code)`|engine.p1|
|REQ-15|P1|멱등 요청 재시도|`(operation, method='GET', attempts=3)`|engine.p1|
|REQ-16|P2|지수 대기 상한 적용|`(attempt, cap=60)`|engine.requests_tools|
|REQ-17|P2|429 Retry-After 반영|`(value, now=None)`|engine.requests_tools|
|REQ-18|P2|요청 간 최소 간격 유지|`(elapsed, interval)`|engine.requests_tools|
|REQ-19|P2|리다이렉트 횟수 제한|`(count, limit=5)`|engine.requests_tools|
|REQ-20|P2|응답 문자 인코딩 결정|`(content_type)`|engine.requests_tools|
|REQ-21|P2|예상 콘텐츠 유형 확인|`(actual, expected)`|engine.requests_tools|
|REQ-22|P2|다운로드 크기 제한|`(parts, limit)`|engine.requests_tools|
|REQ-23|P2|ETag 조건부 조회|`(etag)`|engine.requests_tools|
|REQ-24|P2|만료 시간 기반 공개 응답 캐시|`(entry, now)`|engine.requests_tools|
|REQ-25|P2|비밀값 없는 요청 시간 기록|`(response)`|engine.requests_tools|
|JSN-01|P2|JSON 구문 오류 위치 안내|`(text)`|engine.records|
|JSN-02|P1|표본 필드와 타입 요약|`(document)`|engine.p1|
|JSN-03|P1|객체 배열 경로 후보 찾기|`(document, prefix='', depth=0)`|engine.p1|
|JSN-04|P1|경로로 목록 추출|`(document, dotted)`|engine.p1|
|JSN-05|P2|배열 인덱스 조회|`(arr, index)`|engine.records|
|JSN-06|P2|점이 든 실제 키 처리|`(row, key)`|engine.records|
|JSN-07|P2|누락 키 기본값 처리|`(row, key, default=None)`|engine.records|
|JSN-08|P2|명시적 null과 누락 구분|`(row, key)`|engine.records|
|JSN-09|P2|필드 선택|`(row, keys)`|engine.records|
|JSN-10|P2|출력 열 이름 매핑|`(row, mapping)`|engine.records|
|JSN-11|P2|중첩 객체 평탄화|`(row)`|engine.records|
|JSN-12|P2|하위 목록 행 확장|`(row, key)`|engine.records|
|JSN-13|P2|하위 행에 부모 키 전달|`(row, key, parent)`|engine.records|
|JSN-14|P1|레코드를 표로 정규화|`(records)`|engine.p1|
|JSN-15|P2|키 값 사전을 행으로 변환|`(obj)`|engine.records|
|JSN-16|P2|혼합 타입 탐지|`(rows)`|engine.records|
|JSN-17|P2|필수 키 검사|`(row, keys)`|engine.records|
|JSN-18|P2|기준 스키마와 변경점 비교|`(row, baseline)`|engine.records|
|JSN-19|P2|JSON Lines 순차 읽기|`(lines)`|engine.records|
|JSN-20|P2|레코드 묶음 분할|`(rows, size)`|engine.records|
|HTM-01|P2|BeautifulSoup 문서 생성|`(data)`|engine.html_modules|
|HTM-02|P2|반복 태그 후보 탐색|`(soup)`|engine.html_modules|
|HTM-03|P2|CSS 선택자 후보 제안|`(tag)`|engine.html_modules|
|HTM-04|P2|선택자 매칭 수 검사|`(tag, css)`|engine.html_modules|
|HTM-05|P2|반복 요소 선택|`(tag, css)`|engine.html_modules|
|HTM-06|P2|첫 하위 요소 선택|`(tag, css)`|engine.html_modules|
|HTM-07|P2|표시 텍스트 정리|`(tag)`|engine.html_modules|
|HTM-08|P2|속성 추출|`(tag, name, default='')`|engine.html_modules|
|HTM-09|P2|링크 추출|`(tag)`|engine.html_modules|
|HTM-10|P2|상대 URL 절대화|`(path, base)`|engine.html_modules|
|HTM-11|P2|이미지 주소 추출|`(tag)`|engine.html_modules|
|HTM-12|P2|지연 로딩 이미지 속성 처리|`(tag)`|engine.html_modules|
|HTM-13|P2|해상도별 이미지 후보 분리|`(tag)`|engine.html_modules|
|HTM-14|P2|HTML 표 추출|`(soup)`|engine.html_modules|
|HTM-15|P2|다단 표 헤더 정리|`(frame)`|engine.html_modules|
|HTM-16|P2|병합 셀 확장|`(soup)`|engine.html_modules|
|HTM-17|P2|메타 태그 추출|`(soup)`|engine.html_modules|
|HTM-18|P2|Open Graph 필드 추출|`(soup)`|engine.html_modules|
|HTM-19|P2|JSON-LD 구조화 데이터 추출|`(soup)`|engine.html_modules|
|HTM-20|P2|카테고리 경로 분리|`(tag)`|engine.html_modules|
|HTM-21|P2|다음 페이지 링크 탐색|`(tag)`|engine.html_modules|
|HTM-22|P2|대표 URL 추출|`(tag)`|engine.html_modules|
|HTM-23|P2|스크립트와 스타일 제외|`(soup)`|engine.html_modules|
|HTM-24|P2|dt dd 설명 목록 매핑|`(soup)`|engine.html_modules|
|HTM-25|P2|결과 없음과 선택자 실패 구분|`(soup, css, empty_css)`|engine.html_modules|
|DF-01|P2|행 목록을 표로 변환|`(rows)`|engine.records|
|DF-02|P2|열 선택|`(df, columns)`|engine.records|
|DF-03|P2|열 이름 변경|`(df, mapping)`|engine.records|
|DF-04|P2|열 순서 변경|`(df, columns)`|engine.records|
|DF-05|P2|불필요한 열 삭제|`(df, columns)`|engine.records|
|DF-06|P2|숫자 형 변환|`(s)`|engine.records|
|DF-07|P2|결측 허용 정수 변환|`(s)`|engine.records|
|DF-08|P2|범주형 변환|`(s)`|engine.records|
|DF-09|P1|통화 표기 가격 숫자화|`(records, column)`|engine.p1|
|DF-10|P1|범위 조건 필터|`(records, column, minimum=None, maximum=None, inclusive=True)`|engine.p1|
|DF-11|P2|허용 값 필터|`(df, key, values)`|engine.records|
|DF-12|P2|문자열 포함 필터|`(df, key, text)`|engine.records|
|DF-13|P2|지정 열 결측 행 제거|`(df, keys)`|engine.records|
|DF-14|P2|결측 기본값 채우기|`(df, value)`|engine.records|
|DF-15|P2|그룹별 이전 값 채우기|`(df, group, key)`|engine.records|
|DF-16|P2|중복 행 탐지|`(df, keys)`|engine.records|
|DF-17|P1|지정 키 중복 제거|`(records, subset, keep='first')`|engine.p1|
|DF-18|P2|최신 일자 행 유지|`(df, key, date)`|engine.records|
|DF-19|P1|다중 열 정렬|`(records, by, ascending=True)`|engine.p1|
|DF-20|P2|그룹별 순위|`(df, group, key)`|engine.records|
|DF-21|P2|그룹별 상위 N개|`(df, group, key, n)`|engine.records|
|DF-22|P2|왼쪽 병합|`(df, right, key)`|engine.records|
|DF-23|P2|공통 키 병합|`(df, right, key)`|engine.records|
|DF-24|P2|전체 키 병합|`(df, right, key)`|engine.records|
|DF-25|P2|기준 표에 없는 신규 행 추출|`(df, right, key)`|engine.records|
|DF-26|P2|병합 키 유일성 검사|`(df, key)`|engine.records|
|DF-27|P2|여러 표 세로 결합|`(frames)`|engine.records|
|DF-28|P2|동일 키의 변경 열 비교|`(df, right, key)`|engine.records|
|DF-29|P2|그룹별 합계와 평균|`(df, group, key)`|engine.records|
|DF-30|P2|고유 값 개수 집계|`(df, group, key)`|engine.records|
|DF-31|P2|피벗 테이블 생성|`(df, index, columns, values)`|engine.records|
|DF-32|P2|넓은 표를 긴 표로 변환|`(df, keys)`|engine.records|
|DF-33|P2|리스트 열 행 확장|`(df, key)`|engine.records|
|DF-34|P2|이동 평균 계산|`(s, window)`|engine.records|
|DF-35|P2|그룹별 누적 합계|`(df, group, key)`|engine.records|
|DF-36|P2|0 분모 처리 비율 계산|`(df, num, den)`|engine.records|
|DF-37|P2|재현 가능한 표본 추출|`(df, n, seed=0)`|engine.records|
|DF-38|P2|열별 메모리 사용량 측정|`(df)`|engine.records|
|DF-39|P2|범위 검사 후 숫자 타입 축소|`(series)`|engine.records|
|DF-40|P2|분할 표 집계 결과 병합|`(frames, group, key)`|engine.records|
|XLS-01|P2|엑셀 시트 읽기|`(path, sheet=0)`|engine.storage|
|XLS-02|P2|시트 목록 조회|`(path)`|engine.storage|
|XLS-03|P2|시트 출처 열을 붙여 통합|`(path)`|engine.storage|
|XLS-04|P2|열 범위 선택 읽기|`(path, columns)`|engine.storage|
|XLS-05|P2|문자형 상품코드 앞자리 0 보존|`(path, key)`|engine.storage|
|XLS-06|P2|헤더 시작 행 지정|`(path, row)`|engine.storage|
|XLS-07|P2|읽기 전용 행 순회|`(path)`|engine.storage|
|XLS-08|P1|인덱스 없이 xlsx 저장|`(records, file)`|engine.p1|
|XLS-09|P2|여러 시트 저장|`(frames, path)`|engine.storage|
|XLS-10|P2|행 수 기준 파일 분할|`(df, folder, size)`|engine.storage|
|XLS-11|P2|그룹별 시트 분리|`(df, key, path)`|engine.storage|
|XLS-12|P2|시트명 금지 문자와 충돌 처리|`(name, used=())`|engine.storage|
|XLS-13|P2|헤더 행 고정|`(ws)`|engine.storage|
|XLS-14|P2|자동 필터 설정|`(ws)`|engine.storage|
|XLS-15|P2|상한 있는 열 너비 계산|`(ws, maximum=60)`|engine.storage|
|XLS-16|P2|숫자와 날짜 서식 지정|`(ws, column, fmt)`|engine.storage|
|XLS-17|P2|외부 텍스트 수식 실행 방지|`(value)`|engine.storage|
|XLS-18|P2|기존 문서 복사본에 행 추가|`(path, rows, target)`|engine.storage|
|XLS-19|P2|대용량 순차 기록|`(rows, path)`|engine.storage|
|XLS-20|P2|저장 후 시트 및 행 수 검사|`(path)`|engine.storage|
|PAG-01|P1|페이지 번호 증가|`(state)`|engine.p1|
|PAG-02|P2|offset limit 계산|`(page, limit)`|engine.records|
|PAG-03|P2|다음 커서 갱신|`(state, cursor)`|engine.records|
|PAG-04|P2|다음 URL 따라가기|`(url, next_url)`|engine.records|
|PAG-05|P2|POST 본문 페이지 값 변경|`(body, page)`|engine.records|
|PAG-06|P2|중첩 본문 페이지 위치 갱신|`(row, path, value)`|engine.records|
|PAG-07|P2|총 건수 기반 종료|`(count, total)`|engine.records|
|PAG-08|P2|마지막 페이지 번호 종료|`(page, last)`|engine.records|
|PAG-09|P2|hasMore 플래그 처리|`(obj)`|engine.records|
|PAG-10|P1|빈 목록 종료|`(records)`|engine.p1|
|PAG-11|P1|반복 응답 해시 감지|`(state, payload)`|engine.p1|
|PAG-12|P2|순환 커서 감지|`(cursor, seen)`|engine.records|
|PAG-13|P1|최대 요청 횟수 제한|`(state, maximum=100)`|engine.p1|
|PAG-14|P2|체크포인트 재개|`(checkpoint)`|engine.records|
|PAG-15|P2|페이지 경계 중복 키 제거|`(rows, key, previous)`|engine.records|
|ERR-01|P2|Traceback 파일과 행 번호 추출|`(text)`|engine.requests_tools|
|ERR-02|P2|KeyError 유사 열 제안|`(key, columns)`|engine.requests_tools|
|ERR-03|P2|TypeError 타입 불일치 진단|`(value, expected)`|engine.requests_tools|
|ERR-04|P2|JSONDecodeError 응답 점검|`(text)`|engine.requests_tools|
|ERR-05|P2|시간 초과 원인 분류|`(error)`|engine.requests_tools|
|ERR-06|P2|HTTP 오류 등급 분류|`(status)`|engine.requests_tools|
|ERR-07|P2|문자 인코딩 오류 안내|`(error)`|engine.requests_tools|
|ERR-08|P2|누락 패키지 안내|`(error)`|engine.requests_tools|
|ERR-09|P2|엑셀 파일 잠금 안내|`(path)`|engine.requests_tools|
|ERR-10|P2|메모리 부족 시 분할 제안|`(size)`|engine.requests_tools|
|ERR-11|P2|필드 변경 원인 표시|`(row, expected)`|engine.requests_tools|
|ERR-12|P2|민감값 제거한 오류 로그|`(text)`|engine.requests_tools|
|ERR-13|P2|실패 행 격리|`(rows, required)`|engine.requests_tools|
|ERR-14|P2|완료 지점 원자적 저장|`(path, completed)`|engine.requests_tools|
|ERR-15|P2|처리 성공 실패 수 요약|`(results)`|engine.requests_tools|
|FS-01|P2|확장자별 하위 파일 탐색|`(folder, extension)`|engine.storage|
|FS-02|P2|가상환경과 링크 제외|`(path)`|engine.storage|
|FS-03|P2|CSV 읽기|`(path)`|engine.storage|
|FS-04|P2|CSV 청크 읽기|`(path, size)`|engine.storage|
|FS-05|P1|한글 Excel용 UTF-8 BOM CSV 저장|`(records, file)`|engine.p1|
|FS-06|P2|구분자 후보 판별|`(sample)`|engine.storage|
|FS-07|P2|UTF-8 JSON 저장|`(obj, path)`|engine.storage|
|FS-08|P2|JSON Lines 순차 저장|`(rows, path)`|engine.storage|
|FS-09|P2|임시 파일 후 원자적 교체|`(path, content)`|engine.storage|
|FS-10|P2|동명 파일 버전 분리|`(path)`|engine.storage|
|FS-11|P2|SHA256 파일 해시|`(path)`|engine.storage|
|FS-12|P2|파일별 행 수 목록 생성|`(paths)`|engine.storage|
|FS-13|P2|gzip 순차 압축|`(src, path)`|engine.storage|
|FS-14|P2|날짜별 폴더 분리|`(root, date)`|engine.storage|
|FS-15|P2|헤더 한 번만 기록해 CSV 결합|`(paths, path)`|engine.storage|
|DB-01|P2|연결 수명 관리|`(path)`|engine.storage|
|DB-02|P2|테이블 초기화|`(db)`|engine.storage|
|DB-03|P2|매개변수 바인딩 조회|`(db, key)`|engine.storage|
|DB-04|P2|일괄 삽입|`(db, rows)`|engine.storage|
|DB-05|P2|충돌 키 갱신|`(db, rows)`|engine.storage|
|DB-06|P2|실패 시 롤백|`(db, operations)`|engine.storage|
|DB-07|P2|검색 인덱스 구성|`(db)`|engine.storage|
|DB-08|P2|스키마 버전 이전|`(db, steps)`|engine.storage|
|DB-09|P2|온라인 백업|`(db, path)`|engine.storage|
|DB-10|P2|조회 결과 분할 내보내기|`(db, size)`|engine.storage|
|TXT-01|P2|앞뒤 공백 제거|`(s)`|engine.records|
|TXT-02|P2|연속 공백 정리|`(s)`|engine.records|
|TXT-03|P2|유니코드 정규화|`(s)`|engine.records|
|TXT-04|P2|HTML 엔티티 복원|`(s)`|html|
|TXT-05|P2|정규식 그룹 추출|`(s, pattern)`|engine.records|
|TXT-06|P2|치환 사전 적용|`(s, mapping)`|engine.records|
|TXT-07|P2|구분자별 열 분리|`(s, sep)`|engine.records|
|TXT-08|P2|여러 열 문자열 결합|`(parts, sep=' ')`|engine.records|
|TXT-09|P2|식별자 자릿수 채우기|`(s, width)`|engine.records|
|TXT-10|P2|혼합 날짜 형식 변환|`(values)`|engine.records|
|TXT-11|P2|초와 밀리초 타임스탬프 변환|`(number, unit=None)`|engine.records|
|TXT-12|P2|UTC에서 한국 시간 변환|`(value)`|engine.records|
|TXT-13|P2|월별 기간 키 생성|`(date)`|engine.records|
|TXT-14|P2|시작일부터 종료일까지 날짜 생성|`(start, end)`|engine.records|
|TXT-15|P2|경과 시간 계산|`(start, end)`|engine.records|


## 긴 질문과 코드 수정

engine.long_input은 문자 위치, SHA-256, 인접 구간 순서를 검사하고 중간 요약을 단계별로 합친다. Team은 긴 코드의 변경 전 문자열이 해당 구간에서 유일한지 확인한다. 겹치는 수정은 폐기하며 완성된 소스를 정적 검사한다. 사용자 코드를 실행하지 않는다.

## 대화 기록

engine.journal은 프로젝트별 log 폴더에 일별 UTF-8 Markdown을 추가한다. 파일을 64KiB씩 읽고 SHA-256을 확인한다. 검색 결과는 최대 12개, 자동 참조는 한 건이다. Studio와 Team은 현재 요청과 과거 참고 자료를 구분한다.


## SQLite 대화 기록과 수정 사례 검색

engine.journal이 프로젝트별 SQLite 대화, 처리 이력, 이전 파일 정보를 관리한다. FTS5 trigram과 BM25를 사용한다. 세 글자 미만 검색어 또는 미지원 환경은 SQL 부분 문자열 검색으로 처리한다. 같은 기관·폴더에서 성공 예시와 실패 주의사항을 구분해 Team에 전달한다. 미확인 초안은 직접 선택 또는 이어서 작업할 때 참조한다.

## 서식 보존

app.minimal_edit가 Python 토큰과 AST를 비교해 AI 초안의 불필요한 재정렬을 줄인다. app.project.write_file과 Workspace.diff가 같은 restore_endings 함수를 사용한다. 직접 입력한 공백 수정은 유지한다.


## Windows Anaconda Python 3.14.3

windows_python.bat에서 활성 Conda 환경을 먼저 확인하고 script/windows_check.py에서 버전과 비트 수를 확인한다. check_windows.bat는 모델 다운로드 없이 임시 작업 폴더에서 편집, 검색 및 Python 3.14 문법 검사를 실행한다. 코드 생성 지시와 Ruff 대상 버전도 Python 3.14에 맞췄다.

## 화면 표본과 수동 모델

engine.web_tasks가 옵션 추출, HTML 구간 수정과 표본 기반 코드 요청을 처리한다. app.sql_coach에 집계, 같은 이름의 키 조인, 매개변수 INSERT, 단일 조건 UPDATE를 추가했다. engine.runtime.manager는 Gemma 4 파일 메타데이터 및 등록 시점과의 차이를 검사한다. engine.phi는 수동 요청 종료 시 모델을 내리고 기존 설정을 복구한다.


## 자동 설치와 복구

windows_python.bat가 호환 Python을 선택하거나 사용자용 Python을 설치한다. autostart.py는 패키지 자체 검사, 캐시 복구와 서버 실행을 담당한다. install_model.py는 고정된 배포판과 모델의 해시를 검사한다. server.bind_server는 포트 충돌을 처리하며 Phi.run은 일시적인 통신 오류에 한 번 재시도한다.

## Google 검색

`engine.google_search`가 질문과 선택 코드의 로컬 마스킹, 검색 HTML 구분, 이름 복원, 선택 줄 병합 후보를 담당합니다. 웹 화면의 `google-preview`와 `google-answer`가 이 경로를 호출합니다. 검색 하위 프로세스만 Google에 요청합니다. 실제 AI 개요 수신은 이 환경에서 확인되지 않았습니다.
