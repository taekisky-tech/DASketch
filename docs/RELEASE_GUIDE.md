# GitHub 배포 지침

1. `core/version.py`와 `CHANGELOG.md`에 새 버전을 반영한다. `main`의 정확한 커밋에서 Windows 빌드와 실제 검수를 마친다. 수정은 1.0.1 같은 패치 버전, 기능은 1.1.0 같은 마이너 버전, 큰 호환 변경은 2.0.0 같은 메이저 버전을 사용한다. DASketch의 패치·마이너 번호에는 두 자리 숫자를 쓰지 않는다. 9에서 다음 번호로 올라갈 때 왼쪽 자리를 1 올리고 오른쪽은 0으로 되돌린다(예: 1.2.9 → 1.3.0, 1.9.9 → 2.0.0).
2. DAcad와 동일하게 공식 GitHub Releases의 자산 SHA-256을 사용한다. 배포자 인증서 지문을 설정한 채널은 Authenticode와 타임스탬프도 적용한다. 개인 키와 GitHub 인증정보는 공개 산출물이나 파일에 담지 않는다.
3. [Windows 대응 소스 및 라이선스](THIRD_PARTY_WINDOWS.md)를 확인한다. GNU libiconv 1.18의 공식 대응 소스를 확인하고 필요한 추가 소스 아카이브를 준비한다. 스크립트가 버전이 표시된 로컬 설치본을 `DASketch-Update-x64.exe`로 복사해 배포 자산과 체크섬을 준비한다.
4. `v<버전>` 태그가 동일 `main` 커밋을 가리키게 한 후 명시적으로 푸시한다. 아래 스크립트에서 `-CreateDraft`를 쓰면 GitHub 초안만 작성한다. 기존 동일 버전 자산이나 릴리스는 덮어쓰지 않는다.

```powershell
.\scripts\draft_dasketch_release.ps1 -LibiconvSource '.\build\libiconv-1.18.tar.gz' -CreateDraft
```

초안에서 버전, 바이너리 SHA-256, 변경 사항, DASketch와 LGPL/GPL 의존성 대응 소스를 대조한다. 서명 정책을 설정한 채널은 서명도 확인한다. 새 버전 다운로드 및 설치 복구를 검수하고 승인 기록을 남긴 뒤 GitHub Releases에서 공개한다.
