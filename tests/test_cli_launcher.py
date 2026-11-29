from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPOSITORY = Path(__file__).resolve().parents[1]
LAUNCHER = REPOSITORY / "src/bin/oyo-portable-system-cli"


class CliLauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.python = shutil.which("python3")
        self.assertIsNotNone(self.python)
        self.mock_bin = self.root / "mock-bin"
        self.mock_bin.mkdir()
        self.python_probe = self.mock_bin / "python3"
        self.python_probe.write_text(
            f"#!{self.python}\n"
            "import json, os, sys\n"
            "print(json.dumps({\n"
            "  'argv': sys.argv[1:], 'cwd': os.getcwd(),\n"
            "  'pythonpath': os.environ.get('PYTHONPATH'),\n"
            "  'pythonhome': os.environ.get('PYTHONHOME'),\n"
            "  'pythonuserbase': os.environ.get('PYTHONUSERBASE'),\n"
            "  'no_user_site': os.environ.get('PYTHONNOUSERSITE'),\n"
            "}))\n"
        )
        self.python_probe.chmod(0o755)
        self.untrusted = self.root / "untrusted"
        self.untrusted.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _env(self, **updates: str) -> dict[str, str]:
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join([str(self.mock_bin), os.defpath])
        env["PYTHONPATH"] = str(self.untrusted)
        env["PYTHONHOME"] = str(self.untrusted)
        env["PYTHONUSERBASE"] = str(self.untrusted)
        env.update(updates)
        return env

    def _make_app(self, root: Path, source_checkout: bool) -> None:
        for path in (
            "src/__init__.py",
            "src/main.py",
            "src/core/__init__.py",
            "src/core/controller.py",
        ):
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# test fixture\n")
        if source_checkout:
            (root / "debian").mkdir()
            (root / "debian/control").write_text("Source: test\n")
            (root / "debian/install").write_text("src usr/share/test/\n")

    def _make_source(self, name: str = "checkout") -> tuple[Path, Path]:
        checkout = self.root / name
        self._make_app(checkout, source_checkout=True)
        script = checkout / "src/bin/oyo-portable-system-cli"
        script.parent.mkdir(parents=True)
        shutil.copy2(LAUNCHER, script)
        script.chmod(0o755)
        return checkout, script

    def _make_package(self, name: str = "package") -> tuple[Path, Path, Path]:
        prefix = self.root / name
        app_root = prefix / "usr/share/oyo-portable-system-creator"
        self._make_app(app_root, source_checkout=False)
        script = prefix / "usr/bin/oyo-portable-system-cli"
        script.parent.mkdir(parents=True)
        shutil.copy2(LAUNCHER, script)
        script.chmod(0o755)
        return prefix, app_root, script

    def _run(self, script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(script), *args],
            cwd=cwd or self.root,
            env=self._env(),
            text=True,
            capture_output=True,
            check=False,
        )

    def _probe(self, result: subprocess.CompletedProcess[str]) -> dict[str, object]:
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.strip().splitlines()[-1])

    def test_source_checkout_uses_checkout_root_from_an_unrelated_cwd(self) -> None:
        checkout, script = self._make_source()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()

        result = self._run(script, "--help", cwd=elsewhere)

        probe = self._probe(result)
        self.assertEqual(probe["cwd"], str(checkout))
        self.assertEqual(probe["pythonpath"], str(checkout))
        self.assertEqual(probe["argv"], ["-s", "-m", "src.main", "--help"])
        self.assertEqual(probe["pythonhome"], None)
        self.assertEqual(probe["pythonuserbase"], None)
        self.assertEqual(probe["no_user_site"], "1")

    def test_installed_layout_uses_only_the_application_share_directory(self) -> None:
        _, app_root, script = self._make_package()

        probe = self._probe(self._run(script, "--help"))

        self.assertEqual(probe["cwd"], str(app_root))
        self.assertEqual(probe["pythonpath"], str(app_root))
        self.assertEqual(probe["argv"], ["-s", "-m", "src.main", "--help"])

    def test_cli_subcommand_arguments_are_forwarded_unchanged(self) -> None:
        cases = {
            "create": ["create", "--target", "/dev/test drive", "--source", "", "--dry-run"],
            "backup": ["backup", "--target", "/dev/backup", "--source", "/home/user data", "--yes"],
        }
        for mode, arguments in cases.items():
            with self.subTest(mode=mode):
                checkout, script = self._make_source(name=f"checkout-{mode}")

                probe = self._probe(self._run(script, *arguments))

                self.assertEqual(probe["cwd"], str(checkout))
                self.assertEqual(probe["argv"], ["-s", "-m", "src.main", *arguments])

    def test_unrecognized_location_fails_closed_without_running_python(self) -> None:
        _, _, installed_script = self._make_package()
        misplaced = self.root / "opt/application/bin/oyo-portable-system-cli"
        misplaced.parent.mkdir(parents=True)
        shutil.copy2(installed_script, misplaced)

        result = self._run(misplaced, "--help")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsupported launcher location", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_missing_source_files_are_rejected_without_falling_back(self) -> None:
        checkout, script = self._make_source()
        (checkout / "src/main.py").unlink()

        result = self._run(script, "--help")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a valid source checkout", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_missing_installed_core_file_is_rejected(self) -> None:
        _, app_root, script = self._make_package()
        (app_root / "src/core/controller.py").unlink()

        result = self._run(script, "--help")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("incomplete", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_symlink_launcher_is_rejected(self) -> None:
        _, script = self._make_source()
        link = self.root / "oyo-portable-system-cli"
        link.symlink_to(script)

        result = self._run(link, "--help")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to start through a symbolic link", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_real_source_checkout_help_uses_worktree_without_device_operations(self) -> None:
        env = os.environ.copy()
        for name in ("PYTHONHOME", "PYTHONUSERBASE", "PYTHONPATH"):
            env.pop(name, None)

        result = subprocess.run(
            [str(LAUNCHER), "--help"],
            cwd=self.root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: oyo-portable-system-cli", result.stdout)
        self.assertIn("{create,backup}", result.stdout)

    def test_real_installed_layout_help_uses_isolated_share_tree(self) -> None:
        prefix = self.root / "debian-root"
        app_root = prefix / "usr/share/oyo-portable-system-creator"
        app_root.parent.mkdir(parents=True)
        shutil.copytree(REPOSITORY / "src", app_root / "src")
        script = prefix / "usr/bin/oyo-portable-system-cli"
        script.parent.mkdir(parents=True)
        shutil.copy2(LAUNCHER, script)
        script.chmod(0o755)
        env = os.environ.copy()
        for name in ("PYTHONHOME", "PYTHONUSERBASE", "PYTHONPATH"):
            env.pop(name, None)

        result = subprocess.run(
            [str(script), "--help"],
            cwd=self.root,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: oyo-portable-system-cli", result.stdout)
        self.assertIn("{create,backup}", result.stdout)

    def test_real_interpreter_ignores_cwd_pythonpath_and_user_site_decoys(self) -> None:
        checkout, script = self._make_source(name="trusted-checkout")
        trusted_main = checkout / "src/main.py"
        trusted_main.write_text(
            "import argparse, os\n"
            "from pathlib import Path\n"
            "Path(os.environ['TRUSTED_MAIN_MARKER']).write_text(__file__)\n"
            "argparse.ArgumentParser(prog='trusted-cli').parse_args()\n"
        )

        caller_cwd = self.root / "caller-cwd"
        (caller_cwd / "src").mkdir(parents=True)
        (caller_cwd / "src/__init__.py").write_text("")
        cwd_marker = self.root / "cwd-decoy-loaded"
        (caller_cwd / "src/main.py").write_text(
            f"from pathlib import Path; Path({str(cwd_marker)!r}).touch()\n"
        )

        pythonpath = self.root / "pythonpath-decoy"
        (pythonpath / "src").mkdir(parents=True)
        (pythonpath / "src/__init__.py").write_text("")
        pythonpath_marker = self.root / "pythonpath-decoy-loaded"
        (pythonpath / "src/main.py").write_text(
            f"from pathlib import Path; Path({str(pythonpath_marker)!r}).touch()\n"
        )
        site_marker = self.root / "pythonpath-sitecustomize-loaded"
        (pythonpath / "sitecustomize.py").write_text(
            f"from pathlib import Path; Path({str(site_marker)!r}).touch()\n"
        )

        userbase = self.root / "untrusted-userbase"
        user_site = userbase / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages"
        user_site.mkdir(parents=True)
        user_site_marker = self.root / "user-site-loaded"
        (user_site / "sitecustomize.py").write_text(
            f"from pathlib import Path; Path({str(user_site_marker)!r}).touch()\n"
        )

        env = os.environ.copy()
        env.update(
            {
                "PYTHONPATH": str(pythonpath),
                "PYTHONHOME": str(pythonpath),
                "PYTHONUSERBASE": str(userbase),
                "PYTHONNOUSERSITE": "0",
                "TRUSTED_MAIN_MARKER": str(self.root / "trusted-main-loaded"),
            }
        )
        result = subprocess.run(
            [str(script), "--help"],
            cwd=caller_cwd,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage: trusted-cli", result.stdout)
        self.assertEqual(
            Path(env["TRUSTED_MAIN_MARKER"]).read_text(),
            str(trusted_main),
        )
        for marker in (cwd_marker, pythonpath_marker, site_marker, user_site_marker):
            self.assertFalse(marker.exists(), f"untrusted Python module ran: {marker}")


if __name__ == "__main__":
    unittest.main()
