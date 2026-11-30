from __future__ import annotations

import importlib.util
from importlib.machinery import SourceFileLoader
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
HELPER_SOURCE = ROOT / "libexec/oyo-portable-system-creator-gui"
SPEC = importlib.util.spec_from_loader(
    "oyo_gui_helper", SourceFileLoader("oyo_gui_helper", str(HELPER_SOURCE))
)
assert SPEC is not None and SPEC.loader is not None
HELPER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HELPER)


class PolkitHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.prefix = Path(self.temp.name) / "usr"
        self.helper = self.prefix / "libexec/oyo-portable-system-creator-gui"
        self.app_root = self.prefix / "share/oyo-portable-system-creator"
        self.helper.parent.mkdir(parents=True)
        (self.app_root / "src/gui").mkdir(parents=True)
        (self.app_root / "src/__init__.py").write_text("")
        (self.app_root / "src/gui/__init__.py").write_text("")
        (self.app_root / "src/gui/main_window.py").write_text("def run_gui():\n    return 0\n")
        self.helper.write_text("#!/usr/bin/python3 -I\n")
        for path in [self.prefix, self.prefix / "libexec", self.prefix / "share", self.app_root,
                     self.app_root / "src", self.app_root / "src/gui"]:
            path.chmod(0o755)
        self.helper.chmod(0o755)
        for path in self.app_root.rglob("*.py"):
            path.chmod(0o644)

    def tearDown(self):
        self.temp.cleanup()

    def _run_helper(self, argv=None, **kwargs):
        return HELPER.run(
            argv or [str(self.helper)],
            helper_path=self.helper,
            app_root=self.app_root,
            effective_uid=0,
            expected_owner_uid=os.getuid(),
            trusted_prefix=self.prefix,
            **kwargs,
        )

    def test_execs_only_installed_entrypoint_with_allowlisted_environment_and_fixed_cwd(self):
        calls = {}

        def record_exec(executable, argv, environment):
            calls.update(executable=executable, argv=argv, environment=environment)

        cwd = []
        hostile_environment = {
            "DISPLAY": ":99",
            "XAUTHORITY": "/tmp/session.Xauthority",
            "LANG": "ja_JP.UTF-8",
            "PYTHONPATH": "/tmp/attacker",
            "PYTHONHOME": "/tmp/python",
            "PYTHONUSERBASE": "/tmp/userbase",
            "QT_PLUGIN_PATH": "/tmp/qt-plugins",
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/user-bus",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "WAYLAND_DISPLAY": "wayland-0",
            "LOCPATH": "/tmp/locales",
            "PATH": "/tmp/attacker-bin",
        }
        with mock.patch.dict(os.environ, hostile_environment, clear=True):
            with self.assertRaisesRegex(HELPER.HelperError, "failed to replace"):
                self._run_helper(execve=record_exec, chdir=cwd.append)

        self.assertEqual(cwd, [str(self.app_root)])
        self.assertEqual(calls["executable"], "/usr/bin/python3")
        self.assertEqual(calls["argv"][1], "-I")
        self.assertIn(str(self.app_root), calls["argv"])
        self.assertEqual(
            calls["environment"],
            {
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "DISPLAY": ":99",
                "XAUTHORITY": "/tmp/session.Xauthority",
                "LANG": "ja_JP.UTF-8",
            },
        )
        self.assertNotIn("/tmp/attacker", calls["argv"])
        self.assertNotEqual(calls["environment"]["PATH"], "/tmp/attacker-bin")

    def test_rejects_extra_arguments_and_alternate_invocation_path(self):
        for argv in ([str(self.helper), "--", "/bin/bash"], ["/tmp/copied-helper"]):
            with self.subTest(argv=argv):
                with self.assertRaisesRegex(HELPER.HelperError, "unexpected helper invocation"):
                    self._run_helper(argv, execve=lambda *_: self.fail("must not exec"))

    def test_rejects_non_root_invocation(self):
        with self.assertRaisesRegex(HELPER.HelperError, "must run as root"):
            HELPER.run(
                [str(self.helper)], helper_path=self.helper, app_root=self.app_root,
                effective_uid=1000, expected_owner_uid=os.getuid(), trusted_prefix=self.prefix,
            )

    def test_rejects_missing_or_symlinked_helper_and_application_files(self):
        target = self.prefix / "helper-target"
        target.write_text("helper")
        target.chmod(0o755)
        self.helper.unlink()
        self.helper.symlink_to(target)
        with self.assertRaisesRegex(HELPER.HelperError, "symbolic link"):
            self._run_helper(execve=lambda *_: self.fail("must not exec"))

        self.helper.unlink()
        self.helper.write_text("helper")
        self.helper.chmod(0o755)
        entrypoint = self.app_root / "src/gui/main_window.py"
        entrypoint.unlink()
        with self.assertRaisesRegex(HELPER.HelperError, "required installed path"):
            self._run_helper(execve=lambda *_: self.fail("must not exec"))

    def test_rejects_symlinked_and_group_or_world_writable_application_code(self):
        entrypoint = self.app_root / "src/gui/main_window.py"
        other = self.app_root / "trusted-copy.py"
        other.write_text("def run_gui(): return 0\n")
        other.chmod(0o644)
        entrypoint.unlink()
        entrypoint.symlink_to(other)
        with self.assertRaisesRegex(HELPER.HelperError, "symbolic link"):
            self._run_helper(execve=lambda *_: self.fail("must not exec"))

        entrypoint.unlink()
        entrypoint.write_text("def run_gui(): return 0\n")
        entrypoint.chmod(0o666)
        with self.assertRaisesRegex(HELPER.HelperError, "not root-owned and protected"):
            self._run_helper(execve=lambda *_: self.fail("must not exec"))


if __name__ == "__main__":
    unittest.main()
