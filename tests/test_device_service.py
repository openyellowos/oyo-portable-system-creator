from __future__ import annotations

import unittest
import stat
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.core.errors import AppError

from src.services.device_service import DeviceService


class DummyRunner:
    def run(self, command: list[str], check: bool = True):
        raise AssertionError("runner should not be called in this test")


class DummyLogger:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def info(self, msg: str) -> None:
        self.messages.append(msg)


class DeviceServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = DummyLogger()
        self.service = DeviceService(DummyRunner(), self.logger)

    def test_estimate_required_bytes_logs_gib(self) -> None:
        required = self.service.estimate_required_bytes(95556331463)

        self.assertEqual(required, 114184748478)
        self.assertEqual(
            self.logger.messages[-1],
            "容量見積: copy=89.0 GiB required=106.3 GiB",
        )

    def test_check_capacity_logs_gib(self) -> None:
        self.service.get_device_size_bytes = lambda target_device: 128035676160

        self.service.check_capacity("/dev/sdb", 114184748478)

        self.assertEqual(
            self.logger.messages[-1],
            "容量確認: target=/dev/sdb size=119.2 GiB required=106.3 GiB",
        )

    def test_check_os_does_not_require_openyellow(self) -> None:
        self.service.check_os()


    def test_encrypted_source_preflight_fails_when_cryptroot_hook_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "usr/sbin").mkdir(parents=True)
            (root / "usr/sbin/update-initramfs").write_text("stub")
            (root / "usr/sbin/update-initramfs").chmod(0o755)
            with self.assertRaises(AppError) as raised:
                self.service.check_encrypted_source_support(str(root))
            self.assertEqual(raised.exception.code, "E122")
            self.assertIn(
                "missing usr/share/initramfs-tools/hooks/cryptroot",
                raised.exception.message_params["problems"],
            )
            self.assertIn(
                "missing usr/sbin/cryptsetup",
                raised.exception.message_params["problems"],
            )

    def test_encrypted_source_preflight_accepts_complete_debian_hook_layout(self) -> None:
        required = [
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/share/initramfs-tools/conf-hooks.d/cryptsetup",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        ]
        executables = {
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in required:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\n")
                path.chmod(0o755 if relative in executables else 0o644)
            self.service.check_encrypted_source_support(str(root))
            (root / required[1]).unlink()
            with self.assertRaises(AppError) as raised:
                self.service.check_encrypted_source_support(str(root))
            self.assertEqual(raised.exception.code, "E122")
            self.assertIn(
                "missing usr/share/initramfs-tools/scripts/local-top/cryptroot",
                raised.exception.message_params["problems"],
            )

    def test_encrypted_source_preflight_rejects_missing_cryptsetup(self) -> None:
        required = [
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/share/initramfs-tools/conf-hooks.d/cryptsetup",
            "usr/sbin/update-initramfs",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in required:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\n")
                path.chmod(0o755)
            with self.assertRaises(AppError) as raised:
                self.service.check_encrypted_source_support(str(root))
            self.assertEqual(raised.exception.code, "E122")
            self.assertIn(
                "missing usr/sbin/cryptsetup",
                raised.exception.message_params["problems"],
            )

    def test_encrypted_source_preflight_rejects_non_executable_cryptsetup(self) -> None:
        required = [
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/share/initramfs-tools/conf-hooks.d/cryptsetup",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in required:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\n")
                path.chmod(0o644)
            with self.assertRaises(AppError) as raised:
                self.service.check_encrypted_source_support(str(root))
            self.assertEqual(raised.exception.code, "E122")
            self.assertIn(
                "not executable usr/sbin/cryptsetup",
                raised.exception.message_params["problems"],
            )

    def test_encrypted_source_preflight_uses_mode_not_mount_noexec(self) -> None:
        required = [
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/share/initramfs-tools/conf-hooks.d/cryptsetup",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        ]
        executables = {
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in required:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\n")
                path.chmod(0o755 if relative in executables else 0o644)
            # A noexec mount makes os.access(X_OK) false even when the stored
            # mode is executable; the preflight must rely on the stored mode.
            with patch("src.services.device_service.os.access", return_value=False):
                self.service.check_encrypted_source_support(str(root))

    def test_target_device_identity_captures_block_number_and_diskseq(self) -> None:
        with patch("src.services.device_service.os.stat", return_value=SimpleNamespace(
            st_mode=stat.S_IFBLK, st_rdev=123
        )), patch("pathlib.Path.read_text", autospec=True, return_value="456\n") as read_text:
            identity = self.service.target_device_identity("/dev/sdz")

        self.assertEqual(identity, {"major": 0, "minor": 123, "diskseq": 456})
        self.assertTrue(str(read_text.call_args.args[0]).endswith("0:123/diskseq"))

    def test_target_device_identity_rejects_regular_file(self) -> None:
        with patch("src.services.device_service.os.stat", return_value=SimpleNamespace(
            st_mode=stat.S_IFREG, st_rdev=123
        )):
            with self.assertRaises(AppError) as raised:
                self.service.target_device_identity("/dev/sdz")
        self.assertEqual(raised.exception.code, "E201")

    def test_check_required_commands_requires_dd_and_udevadm(self) -> None:
        for missing_command in ("dd", "udevadm"):
            with self.subTest(command=missing_command):
                with patch(
                    "src.services.device_service.shutil.which",
                    side_effect=lambda command: None if command == missing_command else f"/usr/bin/{command}",
                ):
                    with self.assertRaises(AppError) as raised:
                        self.service.check_required_commands()

                self.assertEqual(raised.exception.code, "E122")
                self.assertEqual(raised.exception.message_params["commands"], missing_command)


if __name__ == "__main__":
    unittest.main()
