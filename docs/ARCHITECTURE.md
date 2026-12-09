# DASketch 구조

| 위치 | 책임 |
| --- | --- |
| `main.py` | Qt 시작, 프로그램 식별, 문서 인수 처리, 단일 인스턴스, 자체 검사 |
| `views/main_window.py`, `views/viewport/` | Qt 작업 공간, 파일·도구 액션, OpenGL 뷰, 스냅·마우스 입력 |
| `tools/`, `core/` | 도구와 편집 명령, 씬 및 메쉬, 실행 취소, 재질·태그·단위 |
| `rust/ingetrazo_core/`, `core/_native.py` | PyO3 네이티브 모듈 및 Python 폴백 |
| `formats/`, `vendor/libredwg/` | IGZ 등 문서 입출력, openskp SKP, ezdxf DXF, LibreDWG 변환 |
| `plugins/`, `core/extensions.py` | 기본 확장, 동일한 Python 확장 연결 규약과 사용자 확장 위치 |
| `i18n/`, `core/brand.py` | 번역 사전과 앱 식별자 |
| `installer/`, `ingetrazo.spec` | 독립 Windows 실행 번들, Inno Setup, 탐색기 미리보기 |
| `core/update_check.py`, `core/windows_update.py`, `views/update_dialog.py` | 안정 릴리스 조회, 검증된 다운로드 및 사용자 선택 |

새 문서의 표시 단위와 스타일은 `MainWindow._apply_new_document_defaults`에서 적용한다. 메쉬 좌표의 내부 단위는 m이다. `.igz` 로더의 기존 값과 이전 파일의 폴백 규칙은 그대로 사용한다.

Windows 환경설정은 Qt의 `HKCU\Software\DASketch\DASketch` 경로에 저장한다. 복구용 자동 저장은 `%APPDATA%\DASketch\DASketch`, 사용자 확장은 `%APPDATA%\DASketch\plugins`, 로그·업데이트 임시 파일은 `%LOCALAPPDATA%\DASketch` 아래에 있다. 각 설치 버전은 설치 디렉터리의 `versions/<버전>` 아래에 있다.

[IngeTrazo 원본 구조 문서](upstream-architecture.md)
