# DASketch 1.0.0 검수 기록

검수일은 2026년 12월 9일이다. Windows 11 x64 22H2 빌드 22621.4317, Python 3.12.14, PySide6 6.11.3, Rust 1.100.1, Inno Setup 6.7.4, NVIDIA GeForce GTX 960 / OpenGL 3.3 환경에서 확인했다.

## 원본과 Windows 모델링

| 검사 | 관찰 결과 |
| --- | --- |
| 변경 전 원본 | IngeTrazo 0.6.4.2를 Windows에서 실제 실행하고 Rust·OpenGL 뷰포트를 확인했다. 이 호스트 Python의 OpenSSL DLL을 보충한 원본 번들에서 `--check`가 통과했다. DASketch 빌드는 해당 Python DLL을 자동 수집한다. |
| 기본 작업 환경 | 실제 Windows Qt 뷰포트에서 한국어, mm·m²·m³, 밝은 회색, 축, 투시, Space·O·H·Shift+Z 기본 연결을 확인했다. |
| 실측 테스트 모델 | 6,000 × 4,000 mm 바닥, 200 mm 두께와 2,700 mm 높이 벽체, 벽을 관통하는 문과 창 개구부를 확인했다. |
| 모델 편집 | 색 재질, 그룹화·복사, 실행 취소 및 다시 실행을 확인했다. |
| 저장 및 재열기 | 한글 디렉터리와 한글 `.igz` 파일명으로 저장 후 그룹 3개와 단위가 유지됨을 확인했다. |
| 가져오기 | 한글 경로의 레포 SKP 샘플을 openskp로, 생성 DXF를 ezdxf로, 공개 LibreDWG 0.15의 `entities-2d.dwg`를 변환 후 가져왔다. |
| 설치본 리소스 | `DASketch.exe --check`에서 Rust·SKP·DWG 의존성, Qt Schannel, 기본 확장 import, 아이콘과 렌더링 리소스 통과. |

모델 검수는 `.venv\Scripts\python.exe scripts/smoke_dasketch_windows.py`로 재현할 수 있다. 결과 JSON, 이미지와 검수 IGZ는 `build/windows-smoke`에 생성된다. 이번 실행에서는 `--out build/windows-smoke-final`을 지정했다.

Windows에서 선별한 파일 형식, 단위, 단축키, 모델링 및 업데이트 자동 검사는 206개 통과, 1개 건너뜀으로 종료했다. Windows Qt 종료 시 발생하는 상류 DLL 해제 충돌을 피하기 위해 테스트 실행기가 앱과 동일한 종료 경로를 사용한다.

## 설치 및 업데이트

| 검사 | 관찰 결과 |
| --- | --- |
| 설치와 실행 | 별도 검수 경로에 설치 후 바탕화면·시작 메뉴 바로가기의 대상 및 실행 파일 버전을 확인했다. 업데이트 네트워크 연결 실패를 모의한 상태에서 `DASketch — 제목 없음` 창을 열고 정상 종료했다. |
| GitHub API | 공개 DASketch 저장소에서 안정 릴리스 없음 응답을 확인했다. |
| 서명·무결성 | Windows에서 공식 서명 표본과 일치하는 배포자 지문을 승인했다. 다른 지문, 잘못된 SHA-256, 미서명 DASketch 설치 파일은 거부했다. 테스트는 공식 Inno Setup 파일을 실행하지 않고 서명만 검사했다. |
| 재설치 및 업데이트 거부 | 최종 설치 파일로 복구 설치한 뒤 설치본의 창에서 `바닥과 벽.igz`를 다시 열었다. 미서명 업데이트 후보는 실제 작업자가 거부했으며 모델 체크섬과 기존 1.0.0 설치 정보가 유지됐다. |
| 정식 업데이트 | DASketch 코드 서명 인증서와 공개 릴리스가 없어 성공 경로의 실제 GitHub 다운로드 → 검증 → 새 버전 설치 연동은 미검증이다. |

## 추가 미검증 범위

별도 Windows 10 설치, 전체 외부 확장 카탈로그, 사용자 실무 파일 전체, 물리적 네트워크 단절, Windows별 SmartScreen 동작은 별도 확인이 필요하다. 전체 상류 테스트는 Windows용 선별 검사로 전환하기 전에 일부만 실행했다.
