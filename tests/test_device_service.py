from __future__ import annotations

import unittest
import json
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


class TargetSelectionSafetyTests(unittest.TestCase):
    FSID = "11111111-2222-3333-4444-555555555555"

    def make_service(
        self,
        root_line: str,
        ancestry: dict[str, str],
        disks: list[dict],
        *,
        btrfs_members: list[str] | None = None,
        dev_members: list[str] | None = None,
        missing_members: list[str] | None = None,
        extra_devinfo: int = 0,
        omit_devinfo_missing: bool = False,
    ) -> DeviceService:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        sysfs = base / "sys"
        dev = base / "dev"
        dev.mkdir(parents=True)
        if btrfs_members is not None:
            devices_dir = sysfs / self.FSID / "devices"
            devices_dir.mkdir(parents=True)
            for member in btrfs_members:
                (devices_dir / member).write_text("", encoding="ascii")
            for member in dev_members if dev_members is not None else btrfs_members:
                (dev / member).write_text("", encoding="ascii")
            devinfo = sysfs / self.FSID / "devinfo"
            for index, _member in enumerate(btrfs_members, start=1):
                (devinfo / str(index)).mkdir(parents=True, exist_ok=True)
                (devinfo / str(index) / "missing").write_text(
                    "0", encoding="ascii"
                )
            next_index = len(btrfs_members) + 1
            for index, _member in enumerate(
                missing_members or [], start=next_index
            ):
                (devinfo / str(index)).mkdir()
                (devinfo / str(index) / "missing").write_text(
                    "1", encoding="ascii"
                )
            for index in range(extra_devinfo):
                entry = devinfo / str(100 + index)
                entry.mkdir()
                (entry / "missing").write_text("0", encoding="ascii")
            if omit_devinfo_missing:
                (devinfo / "999").mkdir()

        class Runner:
            def run(self, command: list[str], check: bool = True):
                if command[:2] == ["findmnt", "-n"]:
                    return SimpleNamespace(stdout=root_line + "\n", returncode=0)
                if command[:2] == ["lsblk", "--inverse"]:
                    name = Path(command[-1]).name
                    return SimpleNamespace(stdout=ancestry.get(name, ""), returncode=0)
                if command[:2] == ["lsblk", "--json"]:
                    return SimpleNamespace(
                        stdout=json.dumps({"blockdevices": disks}), returncode=0
                    )
                raise AssertionError(f"unexpected command: {command}")

        return DeviceService(  # type: ignore[arg-type]
            Runner(), DummyLogger(), btrfs_sysfs_root=sysfs, dev_root=dev
        )

    def btrfs_line(self, source: str = "/dev/sda2[/@]") -> str:
        return f"{source} btrfs {self.FSID}"

    def test_btrfs_root_excludes_system_disk_and_internal_hotplug(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk",
             "tran": "sata", "hotplug": 1, "rm": 0},
            {"name": "sdc", "path": "/dev/sdc", "type": "disk",
             "tran": "sata", "hotplug": 1, "rm": 1},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk",
             "tran": "usb", "hotplug": 0, "rm": 0, "serial": "TESTUSB"},
        ]
        service = self.make_service(
            self.btrfs_line(),
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2"],
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])
        with self.assertRaises(AppError) as root_error:
            service.validate_target_device("/dev/sda")
        self.assertEqual(root_error.exception.code, "E203")
        with self.assertRaises(AppError) as internal_error:
            service.validate_target_device("/dev/sdc")
        self.assertEqual(internal_error.exception.code, "E201")
        service.validate_target_device("/dev/sdb")

    def test_btrfs_multidevice_root_excludes_usb_member(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "sata"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"},
            {"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            self.btrfs_line(),
            {
                "sda2": "/dev/sda2 part\n/dev/sda disk\n",
                "sdb2": "/dev/sdb2 part\n/dev/sdb disk\n",
            },
            disks,
            btrfs_members=["sda2", "sdb2"],
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdc"])
        with self.assertRaises(AppError) as raised:
            service.validate_target_device("/dev/sdb")
        self.assertEqual(raised.exception.code, "E203")
        service.validate_target_device("/dev/sdc")

    def test_btrfs_multidevice_missing_member_fails_closed(self) -> None:
        disks = [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"}]
        service = self.make_service(
            self.btrfs_line(),
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2", "sdb2"],
            dev_members=["sda2"],
        )
        with self.assertRaises(AppError) as raised:
            service.list_target_devices()
        self.assertEqual(raised.exception.code, "E203")
        with self.assertRaises(AppError) as validate_raised:
            service.validate_target_device("/dev/sdc")
        self.assertEqual(validate_raised.exception.code, "E203")

    def test_btrfs_degraded_missing_member_fails_closed(self) -> None:
        disks = [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"}]
        service = self.make_service(
            self.btrfs_line(),
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2"],
            missing_members=["sdb2"],
        )
        with self.assertRaises(AppError) as raised:
            service.list_target_devices()
        self.assertEqual(raised.exception.code, "E203")
        self.assertIn("btrfs member is missing", str(raised.exception))

    def test_btrfs_devinfo_without_missing_fails_closed(self) -> None:
        disks = [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"}]
        service = self.make_service(
            self.btrfs_line(),
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2"],
            omit_devinfo_missing=True,
        )
        with self.assertRaises(AppError) as raised:
            service.list_target_devices()
        self.assertEqual(raised.exception.code, "E203")
        self.assertIn("metadata is incomplete", str(raised.exception))

    def test_btrfs_devices_and_devinfo_count_mismatch_fails_closed(self) -> None:
        disks = [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"}]
        service = self.make_service(
            self.btrfs_line(),
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2"],
            extra_devinfo=1,
        )
        with self.assertRaises(AppError) as raised:
            service.list_target_devices()
        self.assertEqual(raised.exception.code, "E203")
        self.assertIn("disagree", str(raised.exception))

    def test_btrfs_on_mdraid_excludes_all_member_disks(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "sata"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "sata"},
            {"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            self.btrfs_line("/dev/md0[/@]"),
            {"md0": "/dev/md0 raid1\n/dev/sda1 part\n/dev/sda disk\n"
                    "/dev/sdb1 part\n/dev/sdb disk\n"},
            disks,
            btrfs_members=["md0"],
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdc"])
        for disk in ("/dev/sda", "/dev/sdb"):
            with self.assertRaises(AppError) as raised:
                service.validate_target_device(disk)
            self.assertEqual(raised.exception.code, "E203")

    def test_btrfs_missing_or_empty_device_list_fails_closed(self) -> None:
        disks = [{"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb"}]
        for members in (None, []):
            with self.subTest(members=members):
                service = self.make_service(
                    self.btrfs_line(), {}, disks, btrfs_members=members
                )
                with self.assertRaises(AppError) as raised:
                    service.list_target_devices()
                self.assertEqual(raised.exception.code, "E203")

    def test_btrfs_on_luks_member_uses_block_ancestry(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "sata"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            self.btrfs_line("/dev/mapper/btrfs-root[/@]"),
            {"dm-0": "/dev/dm-0 crypt\n/dev/sda4 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["dm-0"],
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])
        with self.assertRaises(AppError) as raised:
            service.validate_target_device("/dev/sda")
        self.assertEqual(raised.exception.code, "E203")

    def test_luks_root_on_usb_is_rejected_and_other_usb_is_allowed(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "usb"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            f"/dev/mapper/oyoport-cryptroot ext4 {self.FSID}",
            {"oyoport-cryptroot": "/dev/mapper/oyoport-cryptroot crypt\n"
                                   "/dev/sda4 part\n/dev/sda disk\n"},
            disks,
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])
        with self.assertRaises(AppError) as raised:
            service.validate_target_device("/dev/sda")
        self.assertEqual(raised.exception.code, "E203")

    def test_lvm_on_nvme_and_multidisk_roots_exclude_all_ancestors(self) -> None:
        disks = [
            {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "tran": "nvme"},
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "usb"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            f"/dev/mapper/vg-root ext4 {self.FSID}",
            {"vg-root": "/dev/mapper/vg-root lvm\n/dev/nvme0n1p2 part\n"
                        "/dev/nvme0n1 disk\n/dev/sda2 part\n/dev/sda disk\n"},
            disks,
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])

    def test_unknown_root_fails_closed(self) -> None:
        disks = [{"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"}]
        cases = (
            ("overlay overlay -", {}),
            (f"/dev/mapper/unknown ext4 {self.FSID}", {"unknown": "mapper crypt\n"}),
        )
        for root_line, ancestry in cases:
            with self.subTest(root_line=root_line):
                service = self.make_service(root_line, ancestry, disks)
                with self.assertRaises(AppError) as raised:
                    service.list_target_devices()
                self.assertEqual(raised.exception.code, "E203")
                with self.assertRaises(AppError) as validate_raised:
                    service.validate_target_device("/dev/sdb")
                self.assertEqual(validate_raised.exception.code, "E203")

    def test_unknown_transport_is_not_considered_usb(self) -> None:
        disks = [
            {"name": "sdb", "path": "/dev/sdb", "type": "disk",
             "tran": None, "hotplug": 1, "rm": 1},
        ]
        service = self.make_service(
            f"/dev/sda2 ext4 {self.FSID}",
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
        )
        self.assertEqual(service.list_target_devices(), [])

    def test_btrfs_metadata_uuid_mismatch_fails_closed(self) -> None:
        disks = [{"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"}]
        other_fsid = "22222222-3333-4444-5555-666666666666"
        service = self.make_service(
            f"/dev/sda2[/@] btrfs {other_fsid}",
            {"sda2": "/dev/sda2 part\n/dev/sda disk\n"},
            disks,
            btrfs_members=["sda2"],
        )
        with self.assertRaises(AppError) as raised:
            service.list_target_devices()
        self.assertEqual(raised.exception.code, "E203")
        self.assertIn(
            "device list is unavailable",
            raised.exception.message_params["reason"],
        )



if __name__ == "__main__":
    unittest.main()
