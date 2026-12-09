# 탱볼 인계

작업 루트는 `E:\Chatgpt Work\DASketch`다. 로컬 `develop`에서 작업을 시작하고 아래 문서로 빌드 및 원본 동기화 작업을 이어 간다.

1. [개발 규칙](../AGENTS.md)과 [구조](ARCHITECTURE.md)를 확인한다. 한국어·표시 단위는 기본값 변경 지점에서, 실제 모델링 오류는 `tools/`, `core/`, Rust 엔진의 해당 경로에서 다룬다.
2. [검수 기록](TEST_REPORT.md)에서 확인한 환경과 재현 절차를 본다. [후속 작업](BACKLOG.md)에서 대상 항목의 기준과 미검증 여부를 확인한다.
3. [Windows 빌드 가이드](BUILD_GUIDE.md)로 설치 파일을 새로 만들고, [원본 동기화](UPSTREAM.md) 절차로 IngeTrazo 변경을 반영한다.
4. [업데이트 구조](UPDATE_GUIDE.md)에서 서명·실행·복구를 확인한다. 정식 공개는 [배포 지침](RELEASE_GUIDE.md)에 따른다.
