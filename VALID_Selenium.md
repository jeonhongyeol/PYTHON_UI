# VALID · Chrome Selenium

압축을 새 폴더에 풀고 Windows에서 start_windows.bat를 실행하세요. 작업 프로그램과 개별 입수 스크립트는 같은 Python 환경을 사용할 수도 있습니다. 생성한 입수 코드를 실행할 PC에는 Chrome과 ChromeDriver가 필요합니다. 미설치 의존성은 인터넷이 연결된 상태에서 아래 명령으로 준비하세요.

    py -3 -m pip install selenium pandas Pillow webdriver-manager tqdm psutil

오프라인 실행 시 Chrome과 버전이 맞는 드라이버를 미리 PATH에 준비하세요. 실제 웹 입수에는 네트워크가 필요합니다.

## 사용 예시

- VALID 크롬 공통함수 가이드
- 셀리늄 엑셀다운로드 방법
- VALID 기관=KOSIS 작업명=price 입수 코드 작성해줘
- 파일로 저장해줘
- 공통코드 없이 셀레늄 입수 코드 작성해줘

미리보기에서 C30 실행 파일과 script/das_common.py를 같은 script 폴더에 두고, url/config.json에 실제 대상 주소를 지정하세요. 기본 C30은 본문 텍스트 입수 예시입니다. 작업 설계에서는 선택자를 지정해 단계별 동작을 작성할 수 있습니다. 예를 들어 #show 클릭 → #title '조회 완료' 검증을 입력하세요. 사용 중인 업무 폴더에 다른 버전의 das_common.py가 있으면 빈 출력 폴더에서 먼저 확인하세요.

기본 템플릿은 with das_common(..., removefile=False)로 실행하며 종료 시 quit이 호출됩니다. 개인 PC용으로 첨부본의 시작 시 다른 Chrome 프로세스 정리와 전역 Manager 생성을 제거하고, 인증서 검사와 샌드박스 기본 보호를 유지했습니다. validate_element를 추가했습니다. 동봉한 공통 모듈은 기존 업무용 원본과 차이가 있으므로 기존 공통 파일을 바로 교체하지 마세요.
