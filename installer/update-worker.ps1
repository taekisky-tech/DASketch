param(
    [Parameter(Mandatory)][string]$Installer,
    [Parameter(Mandatory)][string]$ExpectedSha256,
    [string]$SignerFingerprints = '',
    [switch]$VerifyOnly,
    [int]$ParentId,
    [string]$PreviousExe,
    [string]$NewVersion
)

$ErrorActionPreference = 'Stop'
# A Windows PowerShell child can inherit PowerShell 7's module search path.
$env:PSModulePath = "$PSHOME\Modules"
$env:PYINSTALLER_RESET_ENVIRONMENT = '1'

function Assert-TrustedSetup {
    $sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $Installer).Hash
    if ($sha -ne $ExpectedSha256) { throw 'Setup SHA-256 mismatch' }
    $info = (Get-Item -LiteralPath $Installer).VersionInfo
    if (([string]$info.ProductName).Trim() -cne 'DASketch' -or
        ([string]$info.ProductVersion).Trim() -notin @($NewVersion, "$NewVersion.0")) {
        throw 'Setup product or version does not match the release'
    }
    if (-not $SignerFingerprints) { return }
    $signature = Get-AuthenticodeSignature -LiteralPath $Installer
    if ($signature.Status -ne 'Valid' -or -not $signature.SignerCertificate) {
        throw "Authenticode trust check failed: $($signature.Status)"
    }
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        $certHash = [BitConverter]::ToString($algorithm.ComputeHash(
            $signature.SignerCertificate.RawData)).Replace('-', '')
    } finally {
        $algorithm.Dispose()
    }
    if ($certHash -notin $SignerFingerprints.Split(',')) {
        throw 'Authenticode publisher is not pinned by DASketch'
    }
}

if ($VerifyOnly) {
    try { Assert-TrustedSetup; exit 0 }
    catch { Write-Error -ErrorRecord $_ -ErrorAction Continue; exit 1 }
}

$stage = Split-Path -Parent $Installer
$ready = Join-Path $stage 'install.ready'
$log = Join-Path $stage 'install.log'
$record = 'HKCU:\Software\DASketch\Installation'
$parentProcess = Get-Process -Id $ParentId -ErrorAction SilentlyContinue
$deadline = [DateTime]::UtcNow.AddMinutes(10)
while (-not (Test-Path -LiteralPath $ready)) {
    if (-not $parentProcess -or $parentProcess.HasExited -or [DateTime]::UtcNow -gt $deadline) {
        # Once the parent exits, readiness may have been written before the last check.
        if (-not (Test-Path -LiteralPath $ready)) { exit 2 }
        break
    }
    Start-Sleep -Milliseconds 200
}

$launch = $PreviousExe
$failed = $false
$mayRestore = $false
try {
    if ($parentProcess -and -not $parentProcess.WaitForExit(30000)) {
        throw 'DASketch is still closing'
    }
    $old = Get-ItemProperty -LiteralPath $record
    if ($old.Executable -ne $PreviousExe -or [version]$NewVersion -le [version]$old.Version) {
        throw 'The active installation changed during the update'
    }
    $running = Get-Process -Name DASketch -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -eq $PreviousExe }
    if ($running) { throw 'Close the other DASketch windows and try again' }
    Assert-TrustedSetup
    $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOCLOSEAPPLICATIONS',
                   '/NORESTARTAPPLICATIONS', ('/DIR="' + $old.InstallDir + '"'),
                   ('/LOG="' + $log + '"'))
    $mayRestore = $true
    $setup = Start-Process -FilePath $Installer -ArgumentList $arguments -Wait -PassThru
    if ($setup.ExitCode -ne 0) { throw "Setup exit code: $($setup.ExitCode)" }
    $new = Get-ItemProperty -LiteralPath $record
    $expected = Join-Path $old.InstallDir "versions\$NewVersion\DASketch.exe"
    if ($new.Version -ne $NewVersion -or $new.Executable -ne $expected -or
        -not (Test-Path -LiteralPath $expected -PathType Leaf)) {
        throw 'Setup did not activate the requested version'
    }
    if ((Get-Item -LiteralPath $expected).VersionInfo.ProductVersion -ne $NewVersion) {
        throw 'The new executable version does not match the release'
    }
    $env:INGETRAZO_REQUIRE_RUST = '1'
    $check = Start-Process -FilePath $expected -ArgumentList '--check' -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $stage 'check.out') `
        -RedirectStandardError (Join-Path $stage 'check.err') -Wait -PassThru
    if ($check.ExitCode -ne 0) { throw "New DASketch self-check failed: $($check.ExitCode)" }
    $launch = $expected
} catch {
    $failed = $true
    $_ | Out-String | Add-Content -LiteralPath $log -Encoding UTF8
    if ($mayRestore) {
        try {
            $current = Get-ItemProperty -LiteralPath $record -ErrorAction SilentlyContinue
            if ($current -and $current.Version -ne $old.Version -and $current.Version -ne $NewVersion) {
                throw 'Another update changed the active version'
            }
            $shell = New-Object -ComObject WScript.Shell
            foreach ($folder in @('Desktop', 'Programs')) {
                $link = Join-Path ([Environment]::GetFolderPath($folder)) 'DASketch.lnk'
                if (Test-Path -LiteralPath $link -PathType Leaf) {
                    $shortcut = $shell.CreateShortcut($link)
                    $shortcut.TargetPath = $PreviousExe
                    $shortcut.Save()
                }
            }
            $classes = 'HKCU:\Software\Classes'
            Set-Item -LiteralPath "$classes\DASketch.Document\DefaultIcon" -Value "$PreviousExe,0"
            Set-Item -LiteralPath "$classes\DASketch.Document\shell\open\command" -Value ('"' + $PreviousExe + '" "%1"')
            $dll = Join-Path (Split-Path -Parent $PreviousExe) 'ingetrazo-thumbnail.dll'
            Set-Item -LiteralPath "$classes\CLSID\{07F7A9D2-3B5B-4403-8C15-B778DEAB27B3}\InprocServer32" -Value $dll
            Set-ItemProperty -LiteralPath $record -Name 'Executable' -Value $PreviousExe
            Set-ItemProperty -LiteralPath $record -Name 'Version' -Value $old.Version
        } catch {
            $_ | Out-String | Add-Content -LiteralPath $log -Encoding UTF8
        }
    }
} finally {
    if (Test-Path -LiteralPath $launch -PathType Leaf) {
        Start-Process -FilePath $launch -WorkingDirectory (Split-Path -Parent $launch)
    }
    Remove-Item -LiteralPath $Installer -Force -ErrorAction SilentlyContinue
}

if ($failed) {
    Add-Type -AssemblyName System.Windows.Forms
    [void][System.Windows.Forms.MessageBox]::Show(
        "DASketch update failed. The previous version is available.`n$log", 'DASketch')
    exit 1
}
