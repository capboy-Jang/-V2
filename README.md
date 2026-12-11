# 소나무 지킴이

소나무재선충병 의심목을 신고하고 접수 결과를 조회하는 Streamlit 웹앱이다.

## 실행

프로젝트 루트에서 아래 명령을 실행한 뒤 브라우저에서 `http://127.0.0.1:8502`를 연다. 신고, 처리 현황, QR은 `ui_Design/`의 HTML을 사용한다.
세 화면의 동작은 `app/design.py`에 있으며 브라우저에서 Brython으로 실행된다.

```powershell
uv sync --locked
uv run python app/web.py
```

담당자 관리는 별도의 터미널에서 기존 Streamlit 앱을 실행한다. 두 화면은 같은 저장소를 사용한다.

```powershell
uv run streamlit run app/main.py
```

담당자 화면을 사용하려면 앱 실행 전 PowerShell에서 `PINE_ADMIN_PASSWORD`에 별도 비밀번호를 설정한다. `PINE_ADMIN_NAME`은 변경 이력에 기록할 관리 계정 이름이다. 신고와 사진은 기본적으로 `.runtime/reports.sqlite3`에 저장한다. 저장 경로는 `PINE_DB_PATH`로 지정할 수 있다.

접수 화면의 주소로 같은 신고를 다시 조회할 수 있다. 현장 QR 인쇄 전에는 QR 화면에 휴대전화로 접속할 수 있는 배포 주소를 입력한다. 서버의 기본 QR 주소는 `PINE_PUBLIC_URL`로 지정할 수 있다. GPS는 브라우저에서 위치 권한과 보안 컨텍스트가 필요하며 좌표 직접 입력을 함께 제공한다.

## 산림청 피해 이력 연결

원본 좌표계와 축 순서가 확인되면 적재 도구에 실제 좌표계 코드와 독립적으로 확인한 기준점의 원본 X·Y 및 GPS 위경도를 지정한다. X·Y를 뒤집어야 하는 자료에는 `--swap-xy`를 사용한다. 전체 옵션은 아래 명령으로 확인할 수 있다.

```powershell
uv run python app/import_history.py --help
```

기본 출력은 `.runtime/history.sqlite3`이며 `PINE_HISTORY_DB`로 다른 적재 파일을 지정할 수 있다. 원본 ZIP은 읽기 전용으로 처리한다. 이력 DB 연결 전에도 QR, 신고 접수, 현황 조회, 담당자 처리를 사용할 수 있다.
