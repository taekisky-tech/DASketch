# GitHub 배포 지침

1. `core/version.py`와 `CHANGELOG.md`에 새 버전을 반영한다. `main`의 정확한 커밋에서 Windows 빌드와 실제 검수를 마친다. 수정은 1.0.1 같은 패치 버전, 기능은 1.1.0 같은 마이너 버전, 큰 호환 변경은 2.0.0 같은 메이저 버전을 사용한다.
2. 공개 신뢰 체인의 코드 서명 인증서 SHA-256 지문을 `resources/release-signers.txt`에 반영한 뒤 재빌드한다. 공급자의 서명 도구로 설치 파일에 Authenticode 및 타임스탬프를 적용한다. 개인 키와 GitHub 인증정보는 CI의 공개 산출물이나 파일에 담지 않는다.
3. [Windows 대응 소스 및 라이선스](THIRD_PARTY_WINDOWS.md)를 확인한다. 서명 후 체크섬을 다시 생성한다. GNU libiconv 1.18의 공식 대응 소스를 내려받아 서명 또는 제조자 해시를 확인하고, 필요한 추가 소스 아카이브를 준비한다.
4. `v<버전>` 태그가 동일 `main` 커밋을 가리키게 한 후 명시적으로 푸시한다. 아래 스크립트에서 `-CreateDraft`를 쓰면 GitHub 초안만 작성한다. 기존 동일 버전 자산이나 릴리스는 덮어쓰지 않는다.

```powershell
.\scripts\draft_dasketch_release.ps1 -LibiconvSource '.\build\libiconv-1.18.tar.gz' -CreateDraft
```

초안에서 버전, 서명, 바이너리 SHA-256, 변경 사항, DASketch와 LGPL/GPL 의존성 대응 소스를 대조한다. 새 버전 다운로드 및 설치 복구를 검수하고 승인 기록을 남긴 뒤 GitHub Releases에서 공개한다. GitHub Actions는 설치 빌드 아티팩트만 생성한다.
