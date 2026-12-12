from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.services.optimize_service import OptimizeService


class OptimizeServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.service = OptimizeService()

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_apply_writes_portable_tmpfs_and_journald_settings(self) -> None:
        self.service.apply(self.root)

        journald = (self.root / "etc/systemd/journald.conf.d/portable.conf").read_text(encoding="utf-8")
        tmpfiles = (self.root / "etc/tmpfiles.d/oyo-portable.conf").read_text(encoding="utf-8")
        apt_conf = (self.root / "etc/apt/apt.conf.d/90oyo-portable-cache").read_text(encoding="utf-8")
        profile = (self.root / "etc/profile.d/oyo-portable-cache.sh").read_text(encoding="utf-8")
        session_script = (self.root / "usr/local/bin/oyo-portable-session-cache").read_text(encoding="utf-8")
        autostart = (
            self.root / "etc/xdg/autostart/oyo-portable-session-cache.desktop"
        ).read_text(encoding="utf-8")
        gnome_software_autostart = (
            self.root / "etc/xdg/autostart/org.gnome.Software.desktop"
        ).read_text(encoding="utf-8")

        self.assertIn("Storage=volatile", journald)
        self.assertIn("RuntimeMaxUse=64M", journald)
        self.assertIn("SystemMaxUse=64M", journald)
        self.assertIn("d /tmp 1777 root root -", tmpfiles)
        self.assertIn("d /var/tmp 1777 root root -", tmpfiles)
        self.assertIn("d /tmp/apt-archives 0755 root root -", tmpfiles)
        self.assertIn("d /tmp/apt-archives/partial 0700 _apt root -", tmpfiles)
        self.assertNotIn("d /tmp/apt-archives/partial 0700 root root -", tmpfiles)
        self.assertIn("d /var/log 0755 root root -", tmpfiles)
        self.assertIn("d /var/log/journal 0755 root root -", tmpfiles)
        self.assertIn("d /var/log/apt 0755 root root -", tmpfiles)
        self.assertIn("d /var/log/private 0700 root root -", tmpfiles)
        self.assertIn("d /var/log/PackageKit 0755 root root -", tmpfiles)
        self.assertIn("d /var/lib/apt/lists 0755 root root -", tmpfiles)
        self.assertIn("d /var/lib/apt/lists/partial 0700 _apt root -", tmpfiles)
        self.assertNotIn("d /var/lib/apt/lists/partial 0700 root root -", tmpfiles)
        self.assertIn('Dir::Cache::archives "/tmp/apt-archives";', apt_conf)
        self.assertIn('export XDG_CACHE_HOME="$XDG_RUNTIME_DIR/oyo-cache"', profile)
        self.assertIn("redirect_home_cache_to_ram", session_script)
        self.assertIn("redirect_chrome_runtime_paths_to_ram", session_script)
        self.assertIn("redirect_browser_runtime_paths_to_ram", session_script)
        self.assertIn("$HOME/.config/google-chrome", session_script)
        self.assertIn("$HOME/.config/chromium", session_script)
        self.assertIn("$HOME/.config/microsoft-edge", session_script)
        self.assertIn("$HOME/.config/microsoft-edge-beta", session_script)
        self.assertIn("$HOME/.config/microsoft-edge-dev", session_script)
        self.assertIn("Exec=/usr/local/bin/oyo-portable-session-cache", autostart)
        self.assertIn("Hidden=true", gnome_software_autostart)
        self.assertIn("X-GNOME-Autostart-enabled=false", gnome_software_autostart)

    def test_apply_creates_apt_lists_directories_with_target_owner_and_mode(self) -> None:
        (self.root / "etc").mkdir()
        (self.root / "etc/passwd").write_text(
            "root:x:0:0:root:/root:/bin/bash\n"
            "_apt:x:42:65534::/nonexistent:/usr/sbin/nologin\n",
            encoding="utf-8",
        )
        (self.root / "etc/group").write_text(
            "root:x:0:\nnogroup:x:65534:\n",
            encoding="utf-8",
        )

        with (
            patch("src.services.optimize_service.os.geteuid", return_value=0),
            patch("src.services.optimize_service.os.chown") as chown,
        ):
            self.service.apply(self.root)

        lists = self.root / "var/lib/apt/lists"
        partial = lists / "partial"
        self.assertTrue(lists.is_dir())
        self.assertTrue(partial.is_dir())
        self.assertEqual(lists.stat().st_mode & 0o777, 0o755)
        self.assertEqual(partial.stat().st_mode & 0o777, 0o700)
        chown.assert_any_call(lists, 0, 0)
        chown.assert_any_call(partial, 42, 0)


if __name__ == "__main__":
    unittest.main()
