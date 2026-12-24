# SPDX-License-Identifier: GPL-3.0-or-later
[CmdletBinding()]
param(
    [string]$Python = '.venv\Scripts\python.exe',
    [string]$Iscc = '',
    [Parameter(Mandatory)][string]$DAStudioEngine,
    [Parameter(Mandatory)][string]$DAStudioUpdater,
    [switch]$ReuseNative,
    [switch]$ReuseBundle
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $pythonExe = (Resolve-Path $Python).Path
    $version = & $pythonExe -c 'from core.version import __version__; print(__version__)'
    if ($LASTEXITCODE -or $version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Invalid application version' }

    if (-not $ReuseBundle) {
        New-Item -ItemType Directory -Path build -Force | Out-Null
        $dwgZip = 'build\libredwg-0.15-win64.zip'
        if (-not (Test-Path -LiteralPath $dwgZip)) {
            Invoke-WebRequest -Uri 'https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip' -OutFile $dwgZip
        }
        if ((Get-FileHash -LiteralPath $dwgZip).Hash -ne 'd1470a554df855d6adc6423e6e6dc564ff1ac64506d552c34816ce6b454e23da') {
            throw 'LibreDWG archive SHA-256 mismatch'
        }
        tar.exe -xf $dwgZip -C vendor/libredwg/bin dwg2dxf.exe libredwg-0.dll libiconv-2.dll
        if ($LASTEXITCODE) { throw 'LibreDWG extraction failed' }
        if (-not $ReuseNative) {
            $maturin = Join-Path (Split-Path $pythonExe -Parent) 'maturin.exe'
            & $maturin build --locked --release -m rust/ingetrazo_core/Cargo.toml -o build/wheels
            if ($LASTEXITCODE) { throw 'Rust wheel build failed' }
            $wheel = Get-ChildItem build/wheels/ingetrazo_core-*.whl | Select-Object -First 1
            if (-not $wheel) { throw 'Rust wheel not found' }
            uv pip install --python $pythonExe --reinstall $wheel.FullName
            if ($LASTEXITCODE) { throw 'Rust wheel install failed' }
        }
        & $pythonExe -c 'from core._native import available; assert available()'
        if ($LASTEXITCODE) { throw 'Rust engine does not load' }
        & $pythonExe scripts/gen_dasketch_icon.py
        if ($LASTEXITCODE) { throw 'Icon build failed' }
        & $pythonExe -m PyInstaller ingetrazo.spec --noconfirm
        if ($LASTEXITCODE) { throw 'DASketch bundle build failed' }
    }

    $engine = (Resolve-Path -LiteralPath $DAStudioEngine).Path
    $updater = (Resolve-Path -LiteralPath $DAStudioUpdater).Path
    $engineTarget = Join-Path $root 'dist\DASketch\DAStudioEngine'
    if (Test-Path -LiteralPath $engineTarget) { throw 'Use a new clean bundle; engine target already exists.' }
    Copy-Item -LiteralPath $engine -Destination $engineTarget -Recurse
    Copy-Item -LiteralPath $updater -Destination (Join-Path $root 'dist\DASketch\DAStudioAddonUpdater.exe')
    $env:DASTUDIO_DEV_ENGINE_DIR = $engine
    & $pythonExe -c "from plugins.dastudio_link.update_addon import selected_engine; assert selected_engine() and selected_engine()['version']=='0.2.0'"
    if ($LASTEXITCODE) { throw 'Signed engine verification failed; refusing installer build' }

    $exe = (Resolve-Path 'dist\DASketch\DASketch.exe').Path
    if ((Get-Item -LiteralPath $exe).VersionInfo.FileVersion -ne $version) { throw 'Bundle version mismatch' }
    & $pythonExe scripts/stage_windows_licenses.py dist/DASketch/third-party
    if ($LASTEXITCODE) { throw 'Third-party notice staging failed' }
    $env:INGETRAZO_REQUIRE_RUST = '1'
    $check = Start-Process -FilePath $exe -ArgumentList '--check' -WindowStyle Hidden -PassThru -Wait `
        -RedirectStandardOutput 'build\bundle-check.out' -RedirectStandardError 'build\bundle-check.err'
    Get-Content 'build\bundle-check.out','build\bundle-check.err'
    if ($check.ExitCode) { throw 'Bundled DASketch self-check failed' }

    & .\installer\thumbnail\build.cmd DASketch
    if ($LASTEXITCODE) { throw 'Thumbnail provider build failed' }
    if (-not $Iscc) {
        $candidates = @('.local-toolchain\InnoSetup\ISCC.exe',
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
            "${env:ProgramFiles(x86)}\Inno Setup 7\ISCC.exe", "${env:ProgramFiles}\Inno Setup 7\ISCC.exe")
        $Iscc = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $Iscc) { throw 'Inno Setup 6.7.4+ was not found. Pass -Iscc with its path.' }
    }
    & $Iscc "/DAppVersion=$version" 'installer\dasketch.iss'
    if ($LASTEXITCODE) { throw 'Installer build failed' }

    $name = "DASketch_Setup_$version.exe"
    $setup = Join-Path 'dist\installers' $name
    $sha256 = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    "$sha256  $name" | Set-Content -LiteralPath "$setup.sha256" -Encoding ascii
    if ($env:GITHUB_ACTIONS -eq 'true' -and $version -eq '1.2.5') {
        & .\scripts\verify_dasketch_125_upgrade.ps1 -NewSetup (Resolve-Path $setup).Path -Python $pythonExe -Version $version
    }
    if ($env:GITHUB_ACTIONS -eq 'true' -and $version -eq '1.2.6') {
        & $pythonExe scripts/run_windows_tests.py -q tests/test_dasketch_render_default_prompt.py tests/test_dasketch_partial_patch.py tests/test_skp_hidden_objects.py
        if ($LASTEXITCODE) { throw 'Photoreal prompt or SKP scene regression failed' }
        & .\scripts\verify_dasketch_126_upgrade.ps1 -NewSetup (Resolve-Path $setup).Path -Python $pythonExe -Version $version
    }
    if ($env:GITHUB_ACTIONS -eq 'true' -and $version -eq '1.2.7') {
        & $pythonExe scripts/run_windows_tests.py -q tests/test_dasketch_area_stretch.py
        if ($LASTEXITCODE) { throw 'Area Stretch safety regression failed' }
        & .\scripts\verify_dasketch_127_upgrade.ps1 -NewSetup (Resolve-Path $setup).Path -Python $pythonExe -Version $version
    }
    if ($env:GITHUB_ACTIONS -eq 'true' -and $version -eq '1.2.8') {
        & $pythonExe scripts/run_windows_tests.py -q tests/test_dasketch_render_default_prompt.py tests/test_dasketch_partial_patch.py tests/test_dasketch_completion_and_marks.py tests/test_dasketch_render_tools.py
        if ($LASTEXITCODE) { throw 'Photoreal completion and bounded marked-edit regression failed' }
        & .\scripts\verify_dasketch_128_upgrade.ps1 -NewSetup (Resolve-Path $setup).Path -Python $pythonExe -Version $version
    }
    if ($env:GITHUB_ACTIONS -eq 'true' -and $version -eq '1.2.9') {
        & .\scripts\verify_dasketch_129_upgrade.ps1 -NewSetup (Resolve-Path $setup).Path -Python $pythonExe -Version $version
    }
    Write-Output (Resolve-Path $setup).Path
} finally {
    Pop-Location
}
