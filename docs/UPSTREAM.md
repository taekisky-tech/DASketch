# IngeTrazo 업데이트 관리

기준은 IngeTrazo `v0.6.4.2`, 태그 객체 `f875c7e6c8e62307d81a515cb8904754f9f37b49`, 커밋 `65e2ed8de377faa1909a379b4932050b2ba8e508`이다. [원본 안정 릴리스](https://github.com/ingelibre/ingetrazo/releases/tag/v0.6.4.2)

```powershell
git remote -v
git fetch upstream --tags
git switch develop
git log --oneline HEAD..upstream/main
```

기준 이후의 안정 태그를 검토하고 작업 브랜치에서 `git merge <원본 태그>` 또는 필요한 커밋을 `git cherry-pick`으로 적용한다. 변경 범위가 작으면 모델링·파일·Qt 회귀를 개별 검수한다. 새 안정 버전을 병합하면 기준 커밋과 테스트 기록을 갱신하고 검수 뒤 `main`에 반영한다.

`upstream`은 `https://github.com/ingelibre/ingetrazo.git`, `origin`은 `https://github.com/taekisky-tech/DASketch.git`이다. 원본 태그는 로컬에 둔다. 원본 릴리스 워크플로는 `packaging/upstream-workflows`에 보관하며 DASketch의 자동 게시에 연결하지 않는다.
