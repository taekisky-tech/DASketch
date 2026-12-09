# SPDX-License-Identifier: GPL-3.0-or-later

import hashlib
import io

import pytest

from core import update_check, windows_update as update


def release_data(data):
    version = "1.0.1"
    name = f"DASketch_Setup_{version}.exe"
    digest = hashlib.sha256(data).hexdigest()
    return {"tag_name": f"v{version}", "draft": False, "prerelease": False,
            "assets": [{"name": name, "size": len(data), "digest": f"sha256:{digest}",
                        "browser_download_url": f"{update.PROJECT_URL}/releases/download/v{version}/{name}"}]}


@pytest.mark.parametrize("flag", ["prerelease", "draft"])
def test_only_stable_releases(flag):
    payload = release_data(b"setup")
    payload[flag] = True
    with pytest.raises(update_check.UpdateCheckError):
        update_check.parse_release(payload)


@pytest.mark.parametrize("field,value", [("digest", "sha1:123"), ("size", 0),
                                        ("browser_download_url", "https://example.org/setup.exe")])
def test_untrusted_or_incomplete_asset_is_unavailable(field, value):
    payload = release_data(b"setup")
    payload["assets"][0][field] = value
    assert update_check.parse_release(payload).setup is None


def test_verified_download_reports_progress_and_keeps_installer(tmp_path, monkeypatch):
    data = b"setup" * 100_000
    asset = update_check.parse_release(release_data(data)).setup
    progress = []
    verified = []
    monkeypatch.setattr(update, "user_log_dir", lambda: tmp_path)
    monkeypatch.setattr(update, "_open_asset", lambda url: io.BytesIO(data))
    monkeypatch.setattr(update, "verify_installer", lambda *args: verified.append(args))
    path = update.download_setup(asset, ("TEST",), progress.append)
    assert path.read_bytes() == data
    assert progress == sorted(progress) and progress[-1] == 100
    assert verified == [(path, asset.sha256, ("TEST",))]


@pytest.mark.parametrize("contents,reject_signature", [(b"alter", False), (b"setup", True), (b"", False)])
def test_failed_hash_download_or_signature_removes_staging(tmp_path, monkeypatch, contents, reject_signature):
    asset = update_check.parse_release(release_data(b"setup")).setup
    monkeypatch.setattr(update, "user_log_dir", lambda: tmp_path)
    monkeypatch.setattr(update, "_open_asset", lambda url: io.BytesIO(contents))

    def verify(*args):
        assert reject_signature
        raise update.UpdateInstallError("wrong signer")

    monkeypatch.setattr(update, "verify_installer", verify)
    with pytest.raises(update.UpdateInstallError):
        update.download_setup(asset, ("TEST",), lambda value: None)
    assert not list((tmp_path / "updates").iterdir())


def test_no_signing_identity_blocks_download(monkeypatch):
    asset = update_check.parse_release(release_data(b"setup")).setup
    monkeypatch.setattr(update, "_open_asset", lambda url: pytest.fail("network was used"))
    with pytest.raises(update.UpdateInstallError, match="trusted"):
        update.download_setup(asset, (), lambda value: None)


@pytest.mark.parametrize("url", ["http://github.com/setup.exe", "https://github.com@evil.org/",
                                "https://github.com:8080/", "https://evil.org/"])
def test_unexpected_redirect_is_rejected(url):
    assert not update._download_host(url)
