# SPDX-License-Identifier: GPL-3.0-or-later
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$NewSetup,
  [Parameter(Mandatory)][string]$Python,
  [Parameter(Mandatory)][string]$Version
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'This upgrade check may run only on the disposable Windows Actions runner.'
}
$fixtures = Join-Path $env:RUNNER_TEMP ('dasketch-upgrade-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $fixtures
$old = Join-Path $fixtures 'DASketch-1.2.6.exe'
$path = Join-Path $fixtures 'DASketch'
$oldUrl = 'https://github.com/taekisky-tech/DASketch/releases/download/v1.2.6/DASketch-Update-x64.exe'
Invoke-WebRequest -Uri $oldUrl -OutFile $old
if ((Get-FileHash -LiteralPath $old).Hash -ne '4E2E307CAF8EF47C66A34D513F855929F11CDD5B82CED6E7B0747B82AABD273F') {
    throw 'The previous installer does not match the versioned release checksum.'
}
function Install-ForCheck([string]$installer) {
    $arguments = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- /MERGETASKS=!desktopicon /DIR="{0}"' -f $path
    $setup = Start-Process -FilePath $installer -ArgumentList $arguments -WindowStyle Hidden -Wait -PassThru
    if ($setup.ExitCode -ne 0) { throw "Setup exited with $($setup.ExitCode)" }
}
Install-ForCheck $old
$oldExe = Join-Path $path 'versions\1.2.6\DASketch.exe'
if (-not (Test-Path -LiteralPath $oldExe)) { throw 'The baseline installation did not create DASketch.exe.' }
$oldHash = (Get-FileHash -LiteralPath $oldExe).Hash
$pre = & $Python -c 'from PySide6.QtCore import QSettings; s=QSettings("DASketch","DASketch"); s.setValue("release-ci/profile-sentinel","keep-existing-preferences"); s.sync(); p=QSettings("DASketch","실사화"); p.setValue("render", "{\x22Prompt\x22:\x22custom-existing-prompt\x22}"); p.sync(); print(s.value("release-ci/profile-sentinel"))'
if ($LASTEXITCODE -or $pre -ne 'keep-existing-preferences') { throw 'Could not create the isolated preference fixture.' }
Install-ForCheck $NewSetup
$registry = Get-ItemProperty -LiteralPath 'HKCU:\Software\DASketch\Installation'
$current = Join-Path $path "versions\$Version\DASketch.exe"
if ($registry.Version -ne $Version -or $registry.Executable -ine $current -or -not (Test-Path -LiteralPath $current)) {
    throw 'The installed version or executable registration is incorrect.'
}
if ((Get-FileHash -LiteralPath $oldExe).Hash -ne $oldHash) { throw 'The old executable changed during upgrade.' }
$after = & $Python -c 'from PySide6.QtCore import QSettings; print(QSettings("DASketch","DASketch").value("release-ci/profile-sentinel"))'
$custom = & $Python -c 'from PySide6.QtCore import QSettings; import json; print(json.loads(QSettings("DASketch","실사화").value("render"))["Prompt"])'
if ($LASTEXITCODE -or $custom -ne 'custom-existing-prompt') { throw 'Custom render prompt changed during update.' }
if ($LASTEXITCODE -or $after -ne 'keep-existing-preferences') { throw 'Existing settings did not survive the upgrade.' }
$stdout = Join-Path $fixtures 'check.out'
$stderr = Join-Path $fixtures 'check.err'
$check = Start-Process -FilePath $current -ArgumentList '--check' -WindowStyle Hidden -Wait -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
if ($check.ExitCode -ne 0) {
    Get-Content -LiteralPath $stdout,$stderr -ErrorAction SilentlyContinue
    throw 'Installed program self-check failed.'
}
Write-Output "Verified isolated upgrade 1.2.6 -> $Version, preserved existing preferences and old binary, installed self-check passed."