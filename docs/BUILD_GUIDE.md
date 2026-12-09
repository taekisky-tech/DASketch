# Windows 빌드 가이드

Windows x64에서 Python 3.12, Git, uv, MSVC C++ Build Tools, Rust stable MSVC와 Inno Setup 6.7.4 이상을 사용한다. OpenGL 3.3을 지원하는 드라이버에서 화면을 검수한다.

```powershell
uv venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r requirements-windows.lock
rustup toolchain install stable --profile minimal
.\scripts\build_dasketch_windows.ps1
```

스크립트는 체크섬을 확인한 LibreDWG 0.15를 준비하고, `Cargo.lock`으로 Rust 엔진을 빌드한다. PyInstaller 번들 자체 검사 후 Inno Setup 설치 파일과 SHA-256을 `dist/installers`에 생성한다. `-Python`과 `-Iscc`로 도구 위치를 지정할 수 있다. `-ReuseNative` 및 `-ReuseBundle`은 로컬 검수 때 같은 산출물을 재사용하는 옵션이다.

소스 실행은 `.venv\Scripts\python.exe main.py`로 시작한다. 설치 파일과 같은 고정 패키지 버전을 사용한다. `DASketch.exe --check`는 번들 데이터, Rust·SKP·DWG 의존성 및 기본 확장 import를 검사한다. 디버깅할 때는 콘솔에서 표준 출력과 오류를 파일에 기록한다.

Actions의 `DASketch Windows`를 수동으로 실행하면 테스트를 시작한다. 설치 파일도 만들려면 `build_installer`를 선택한다. 테스트 성공 후 생성된 `dasketch-windows-x64-local-test` 아티팩트를 받을 수 있다. 서명과 초안은 [배포 지침](RELEASE_GUIDE.md)에 연결된다.
