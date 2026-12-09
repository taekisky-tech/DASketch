# SPDX-License-Identifier: GPL-3.0-or-later
[CmdletBinding()]
param(
    [string]$Python = '.venv\Scripts\python.exe',
    [Parameter(Mandatory)][string]$LibiconvSource,
    [string[]]$AdditionalSourceArchives = @(),
    [switch]$CreateDraft
)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $pythonExe = (Resolve-Path $Python).Path
    $version = & $pythonExe -c 'from core.version import __version__; print(__version__)'
    if ($LASTEXITCODE -or $version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Invalid version' }
    $tag = "v$version"
    $head = git rev-parse HEAD
    if ($LASTEXITCODE) { throw 'Cannot read git commit' }
    if (git status --porcelain) { throw 'The corresponding work tree must be clean' }
    $setup = (Resolve-Path "dist/installers/DASketch_Setup_$version.exe").Path
    $setupVersion = ([string](Get-Item -LiteralPath $setup).VersionInfo.ProductVersion).Trim()
    if ($setupVersion -notin @($version, "$version.0")) { throw 'Setup version mismatch' }
    $hash = (Get-FileHash -LiteralPath $setup).Hash.ToLowerInvariant()
    & $pythonExe -c 'from pathlib import Path; from core.windows_update import trusted_signers,verify_installer; import sys; verify_installer(Path(sys.argv[1]),sys.argv[2],trusted_signers(),sys.argv[3])' $setup $hash $version
    if ($LASTEXITCODE) { throw 'Setup identity or verification failed' }

    $libiconv = (Resolve-Path $LibiconvSource).Path
    if ((Split-Path -Leaf $libiconv) -ne 'libiconv-1.18.tar.gz' -or
        (Get-FileHash -LiteralPath $libiconv).Hash -ne '3b08f5f4f9b4eb82f151a7040bfd6fe6c6fb922efe4b1659c66ea933276965e8') {
        throw 'Use the official GNU libiconv 1.18 source'
    }
    $stage = Join-Path (Get-Location) "dist\release-$version"
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    $assetName = & $pythonExe -c 'from core.windows_update import UPDATE_ASSET_NAME; print(UPDATE_ASSET_NAME)'
    if ($LASTEXITCODE -or -not $assetName) { throw 'Could not determine the update asset name' }
    $updateAsset = Join-Path $stage $assetName
    Copy-Item -LiteralPath $setup -Destination $updateAsset
    $libiconvAsset = Join-Path $stage 'libiconv-1.18.tar.gz'
    if ($libiconv -ne $libiconvAsset) { Copy-Item -LiteralPath $libiconv -Destination $libiconvAsset }
    $archive = Join-Path $stage "DASketch_Source_$version.zip"
    git archive --format=zip --prefix="DASketch-$version/" --output=$archive $head
    if ($LASTEXITCODE) { throw 'Corresponding source archiving failed' }

    $libredwg = Join-Path $stage 'libredwg-0.15.tar.xz'
    if (-not (Test-Path -LiteralPath $libredwg)) {
        Invoke-WebRequest -Uri 'https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15.tar.xz' -OutFile $libredwg
    }
    if ((Get-FileHash -LiteralPath $libredwg).Hash -ne 'fa24ad4798fcb68ac3432bc6658f037a58d094bde764fa2ca32d86a25266b48d') {
        throw 'LibreDWG source SHA-256 mismatch'
    }
    $sourceAssets = @($archive, $libredwg, $libiconvAsset) + @($AdditionalSourceArchives | ForEach-Object { (Resolve-Path $_).Path })
    $assets = @($updateAsset) + $sourceAssets
    $sums = Join-Path $stage 'SHA256SUMS.txt'
    $assets | ForEach-Object { '{0}  {1}' -f (Get-FileHash -LiteralPath $_).Hash.ToLowerInvariant(), (Split-Path -Leaf $_) } |
        Set-Content -LiteralPath $sums -Encoding ascii
    $notes = Join-Path $stage 'RELEASE_NOTES.md'
    $changelog = Get-Content -LiteralPath CHANGELOG.md -Raw -Encoding UTF8
    $entry = [regex]::Match($changelog, '(?ms)^## \[' + [regex]::Escape($version) + '\][^\r\n]*\r?\n(.+?)(?=^## |\z)')
    if (-not $entry.Success) { throw "CHANGELOG.md needs an entry for $version" }
    $entry.Groups[1].Value.Trim() + "`n`nSource commit: $head" | Set-Content -LiteralPath $notes -Encoding utf8
    if ($CreateDraft) {
        $localTagCommit = git rev-parse "$tag^{commit}"
        if ($LASTEXITCODE -or $localTagCommit -ne $head) { throw "Create and push the tag $tag for this exact commit first" }
        gh release create $tag @assets $sums --repo taekisky-tech/DASketch --verify-tag --draft `
            --title "DASketch $version" --notes-file $notes
        if ($LASTEXITCODE) { throw 'GitHub draft creation failed' }
    }
    Write-Output $stage
} finally {
    Pop-Location
}
