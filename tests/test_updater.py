"""
Unit tests for the Auto-Updater and Version Management Engine.
"""

from unittest.mock import MagicMock, patch
import pytest

from src.utils.updater import (
    CURRENT_VERSION,
    check_for_updates,
    is_newer_version,
    normalize_version,
)


class TestUpdater:
    def test_normalize_version(self):
        assert normalize_version("v1.0.0") == "1.0.0"
        assert normalize_version("V2.3.4") == "2.3.4"
        assert normalize_version("  1.2.0  ") == "1.2.0"
        assert normalize_version("v1.5-beta") == "1.5"

    def test_is_newer_version(self):
        assert is_newer_version("1.1.0", "1.0.0") is True
        assert is_newer_version("2.0.0", "1.9.9") is True
        assert is_newer_version("1.0.1", "1.0.0") is True
        assert is_newer_version("1.0.0", "1.0.0") is False
        assert is_newer_version("0.9.9", "1.0.0") is False
        assert is_newer_version("v1.2.0", "v1.0.0") is True

    @patch("urllib.request.urlopen")
    def test_check_for_updates_available(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = b"""{
            "tag_name": "v1.2.0",
            "name": "Release v1.2.0 - Security Patches",
            "body": "Added new vulnerability audit capabilities.",
            "published_at": "2026-09-01T12:00:00Z",
            "html_url": "https://github.com/adchhabria/Ninjaone-Infra-Dashboard/releases/tag/v1.2.0",
            "assets": [
                {
                    "name": "Ninjaone-Infra-Dashboard.exe",
                    "browser_download_url": "https://github.com/adchhabria/Ninjaone-Infra-Dashboard/releases/download/v1.2.0/Ninjaone-Infra-Dashboard.exe"
                }
            ]
        }"""
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = check_for_updates()
        assert res["success"] is True
        assert res["update_available"] is True
        assert res["latest_version"] == "v1.2.0"
        assert "Ninjaone-Infra-Dashboard.exe" in res["download_url"]

    @patch("urllib.request.urlopen")
    def test_check_for_updates_already_latest(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = f"""{{
            "tag_name": "v{CURRENT_VERSION}",
            "name": "Latest Release",
            "body": "Current production release.",
            "published_at": "2026-09-17T12:00:00Z",
            "html_url": "https://github.com/adchhabria/Ninjaone-Infra-Dashboard/releases/tag/v{CURRENT_VERSION}",
            "assets": []
        }}""".encode("utf-8")
        mock_urlopen.return_value.__enter__.return_value = mock_response

        res = check_for_updates()
        assert res["success"] is True
        assert res["update_available"] is False
        assert res["latest_version"] == f"v{CURRENT_VERSION}"

    def test_update_state_management(self):
        from src.utils.updater import get_update_state, reset_update_state, _set_update_state

        reset_update_state()
        state = get_update_state()
        assert state["status"] == "idle"
        assert state["progress"] == 0

        _set_update_state(status="downloading", progress=45, downloaded_mb=12.5, total_mb=25.0)
        state2 = get_update_state()
        assert state2["status"] == "downloading"
        assert state2["progress"] == 45
        assert state2["downloaded_mb"] == 12.5

        reset_update_state()
        assert get_update_state()["status"] == "idle"

    def test_start_auto_update_empty_url(self):
        from src.utils.updater import start_auto_update
        ok, msg = start_auto_update("")
        assert ok is False
        assert "download url" in msg.lower()

    @patch("threading.Thread")
    def test_start_auto_update_valid_url(self, mock_thread):
        from src.utils.updater import start_auto_update, reset_update_state
        reset_update_state()
        ok, msg = start_auto_update("https://github.com/fake/url.exe", expected_sha256="a" * 64)
        assert ok is True
        mock_thread.return_value.start.assert_called_once()
        reset_update_state()

    def test_start_auto_update_rejects_missing_checksum(self):
        from src.utils.updater import start_auto_update
        ok, msg = start_auto_update("https://github.com/fake/url.exe")
        assert ok is False
        assert "checksum" in msg.lower()

    def test_run_update_download_rejects_sha256_mismatch(self, tmp_path, monkeypatch):
        import io
        from src.utils.updater import _run_update_download, get_update_state, reset_update_state

        reset_update_state()
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))

        fake_resp = MagicMock()
        fake_resp.headers = {"content-length": "11"}
        fake_resp.read.side_effect = [b"hello world", b""]
        fake_cm = MagicMock()
        fake_cm.__enter__.return_value = fake_resp

        with patch("urllib.request.urlopen", return_value=fake_cm):
            _run_update_download("https://github.com/fake/app.exe", expected_sha256="0" * 64)

        st = get_update_state()
        assert st["status"] == "failed"
        assert "Checksum verification failed" in (st["error"] or "")
        assert not (tmp_path / "Ninjaone_Update_Payload.exe").exists()
        reset_update_state()

    def test_launcher_has_no_unattended_git_pull(self):
        from pathlib import Path
        launcher_src = Path("launcher.py").read_text(encoding="utf-8")
        assert "git" not in launcher_src or "pull" not in launcher_src


