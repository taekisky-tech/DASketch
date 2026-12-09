# SPDX-License-Identifier: GPL-3.0-or-later
"""Download and verify a DASketch Windows installer, then hand off to Setup."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from core.brand import PROJECT_URL
from core.paths import app_root, user_log_dir
from core.tls import https_context
from core.version import USER_AGENT

INSTALL_KEY = r"Software\DASketch\Installation"
UPDATE_ASSET_NAME = "DASketch-Update-x64.exe"
MAX_BYTES = 512 * 1024 * 1024
RELEASE_VERSION = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}")
_HEX_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_ASSET_HOSTS = {"github.com", "release-assets.githubusercontent.com",
                "objects.githubusercontent.com"}


class UpdateInstallError(Exception):
    """A download or handoff could not run safely."""


@dataclass(frozen=True)
class SetupAsset:
    name: str
    url: str
    size: int
    sha256: str
    version: str


def release_asset(version: str, assets) -> SetupAsset | None:
    if not RELEASE_VERSION.fullmatch(version) or not isinstance(assets, list):
        return None
    name = UPDATE_ASSET_NAME
    url = f"{PROJECT_URL}/releases/download/v{version}/{name}"
    matches = [item for item in assets if isinstance(item, dict) and item.get("name") == name]
    if len(matches) != 1:
        return None
    item = matches[0]
    size, digest = item.get("size"), str(item.get("digest", ""))
    algorithm, _, sha = digest.partition(":")
    if (item.get("state") != "uploaded" or type(size) is not int
            or not 0 < size <= MAX_BYTES or algorithm != "sha256"
            or not _HEX_SHA256.fullmatch(sha) or item.get("browser_download_url") != url):
        return None
    return SetupAsset(name, url, size, sha.lower(), version)


def trusted_signers() -> tuple[str, ...]:
    try:
        lines = (app_root() / "resources" / "release-signers.txt").read_text("utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise UpdateInstallError("Could not read the DASketch publisher configuration") from exc
    values = tuple(line.strip().upper() for line in lines
                   if line.strip() and not line.lstrip().startswith("#"))
    if any(not _HEX_SHA256.fullmatch(value) for value in values):
        raise UpdateInstallError("Invalid DASketch publisher fingerprint")
    return values


def installed_executable() -> Path | None:
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALL_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            exe = Path(winreg.QueryValueEx(key, "Executable")[0]).resolve()
        if exe == Path(sys.executable).resolve() and exe.is_file():
            return exe
    except (OSError, TypeError, ValueError):
        pass
    return None


def _download_host(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc.lower() in _ASSET_HOSTS)


class _ReleaseRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _download_host(newurl):
            raise UpdateInstallError("Unrecognized release download host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_asset(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener(_ReleaseRedirects(),
        urllib.request.HTTPSHandler(context=https_context()))
    return opener.open(request, timeout=20)


def _powershell(**parameters) -> list[str]:
    """Run bundled application logic as a PowerShell command without changing policy."""
    binary = Path(os.environ.get("SystemRoot", r"C:\Windows")) / (
        "System32/WindowsPowerShell/v1.0/powershell.exe")
    script = (app_root() / "installer" / "update-worker.ps1").read_text("utf-8-sig")
    args = []
    for name, value in parameters.items():
        args.append(f"-{name}")
        if value is not True:
            args.append("'" + str(value).replace("'", "''") + "'")
    command = "& {\n" + script + "\n} " + " ".join(args)
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    return [str(binary), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def verify_installer(path: Path, sha256: str, signers: tuple[str, ...], version: str) -> None:
    if sys.platform != "win32" or not RELEASE_VERSION.fullmatch(version):
        raise UpdateInstallError("A Windows setup and release version are required")
    try:
        command = _powershell(Installer=path, ExpectedSha256=sha256,
                              SignerFingerprints=",".join(signers), NewVersion=version, VerifyOnly=True)
        result = subprocess.run(command, timeout=90, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateInstallError("Windows could not verify the setup signature") from exc
    if result.returncode:
        raise UpdateInstallError("The setup hash, product version or configured publisher could not be verified")


def download_setup(asset: SetupAsset, signers: tuple[str, ...], progress) -> Path:
    if not _download_host(asset.url) or not 0 < asset.size <= MAX_BYTES:
        raise UpdateInstallError("Invalid setup asset")
    stage = None
    try:
        base = user_log_dir() / "updates"
        base.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="setup-", dir=base))
        path = stage / asset.name
        digest = hashlib.sha256()
        count = 0
        with _open_asset(asset.url) as response, path.open("xb") as target:
            while chunk := response.read(256 * 1024):
                count += len(chunk)
                if count > asset.size:
                    raise UpdateInstallError("Installer exceeded the advertised size")
                digest.update(chunk)
                target.write(chunk)
                progress(count * 100 // asset.size)
        if count != asset.size or not hmac.compare_digest(digest.hexdigest(), asset.sha256):
            raise UpdateInstallError("Installer SHA-256 mismatch or partial download")
        verify_installer(path, asset.sha256, signers, asset.version)
        return path
    except (OSError, ValueError, http.client.HTTPException, UpdateInstallError) as exc:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        raise UpdateInstallError(str(exc)) from exc


def prepare_install(path: Path, asset: SetupAsset, signers: tuple[str, ...]):
    exe = installed_executable()
    if exe is None or not RELEASE_VERSION.fullmatch(asset.version):
        raise UpdateInstallError("An installed DASketch is required")
    stage = path.parent
    try:
        command = _powershell(Installer=path, ExpectedSha256=asset.sha256,
                              SignerFingerprints=",".join(signers), ParentId=os.getpid(),
                              PreviousExe=exe, NewVersion=asset.version)
        return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, cwd=stage,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as exc:
        raise UpdateInstallError("Could not start the DASketch update worker") from exc
