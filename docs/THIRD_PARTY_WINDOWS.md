# Windows 배포 저작권 및 소스

DASketch는 Marco Sumari Tellez와 IngeTrazo 기여자가 개발한 IngeTrazo의 GPL-3.0-or-later 파생 프로젝트다. 설치본의 `LICENSE`와 `AUTHORS`, 원본 문서와 파일별 저작권 고지를 함께 제공한다.

- DASketch 및 IngeTrazo, Rust 엔진, 탐색기 미리보기 소스는 [DASketch 소스 저장소](https://github.com/taekisky-tech/DASketch)와 출시별 `DASketch_Source_<버전>.zip`에 있다. Rust 크레이트의 정확한 버전과 체크섬은 `rust/ingetrazo_core/Cargo.lock`에 있다.
- Windows용 DWG 변환기와 DLL은 [LibreDWG 0.15](https://github.com/LibreDWG/libredwg/releases/tag/0.15)의 공식 x64 빌드다. GPL 적용 대응 소스 `libredwg-0.15.tar.xz`와 그 Windows 아카이브가 사용하는 [GNU libiconv 소스](https://ftp.gnu.org/pub/gnu/libiconv/)를 배포 초안에 함께 첨부한다. 원본 프로젝트의 빌드·해시 정보는 `vendor/libredwg/SOURCES.md`에서 확인한다.
- Python, Qt/PySide6, PyInstaller, NumPy, ezdxf, manifold3d, truststore, openskp와 전이 의존성의 배포 고지는 `third-party/licenses`와 `third-party/python-packages.txt`에 있다. 정확한 Qt/PySide 버전의 [Qt 소스](https://download.qt.io/official_releases/qt/)와 [Qt for Python 소스](https://download.qt.io/official_releases/QtForPython/)는 각 프로젝트에서 받을 수 있다. PyInstaller 버전별 소스와 부트로더 예외는 [PyInstaller](https://github.com/pyinstaller/pyinstaller)에서 확인한다. `openskp` 소스 리비전은 `requirements.txt`에 고정한다.
- 기존 리소스 및 샘플의 고지는 `resources/`와 `examples/`에 있다. 기존 확장 API와 `.igz` 포맷도 원본과 동일한 라이선스 및 고지를 따른다.

배포자는 실제 패키지에 포함된 파일과 대응 소스, 라이선스 및 고지 파일의 일치를 [배포 지침](RELEASE_GUIDE.md)에 따라 확인한다.
