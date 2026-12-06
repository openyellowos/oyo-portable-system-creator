from __future__ import annotations

import unittest
import json
import stat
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
    @staticmethod
    def make_service(source: str, ancestry: str, disks: list[dict]) -> DeviceService:
        class Runner:
            def run(self, command: list[str], check: bool = True):
                if command[:2] == ["findmnt", "-n"]:
                    return SimpleNamespace(stdout=source + "\\n")
                if command[:2] == ["lsblk", "--inverse"]:
                    return SimpleNamespace(stdout=ancestry)
                if command[:2] == ["lsblk", "--json"]:
                    return SimpleNamespace(stdout=json.dumps({"blockdevices": disks}))
                raise AssertionError(f"unexpected command: {command}")

        return DeviceService(Runner(), DummyLogger())  # type: ignore[arg-type]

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
            "/dev/sda2[/@]",
            "/dev/sda2 part\\n/dev/sda disk\\n",
            disks,
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])
        with self.assertRaises(AppError) as root_error:
            service.validate_target_device("/dev/sda")
        self.assertEqual(root_error.exception.code, "E203")
        with self.assertRaises(AppError) as internal_error:
            service.validate_target_device("/dev/sdc")
        self.assertEqual(internal_error.exception.code, "E201")
        service.validate_target_device("/dev/sdb")

    def test_luks_root_on_usb_is_rejected_and_other_usb_is_allowed(self) -> None:
        disks = [
            {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "usb"},
            {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"},
        ]
        service = self.make_service(
            "/dev/mapper/oyoport-cryptroot",
            "/dev/mapper/oyoport-cryptroot crypt\\n/dev/sda4 part\\n/dev/sda disk\\n",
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
            "/dev/mapper/vg-root",
            "/dev/mapper/vg-root lvm\\n/dev/nvme0n1p2 part\\n"
            "/dev/nvme0n1 disk\\n/dev/sda2 part\\n/dev/sda disk\\n",
            disks,
        )
        self.assertEqual([x["path"] for x in service.list_target_devices()], ["/dev/sdb"])

    def test_unknown_root_fails_closed(self) -> None:
        disks = [{"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb"}]
        for source, ancestry in (("overlay", ""), ("/dev/mapper/unknown", "mapper crypt\\n")):
            with self.subTest(source=source):
                service = self.make_service(source, ancestry, disks)
                with self.assertRaises(AppError) as raised:
                    service.list_target_devices()
                self.assertEqual(raised.exception.code, "E203")
                with self.assertRaises(AppError):
                    service.validate_target_device("/dev/sdb")

    def test_unknown_transport_is_not_considered_usb(self) -> None:
        disks = [
            {"name": "sdb", "path": "/dev/sdb", "type": "disk",
             "tran": None, "hotplug": 1, "rm": 1},
        ]
        service = self.make_service("/dev/sda2", "/dev/sda2 part\\n/dev/sda disk\\n", disks)
        self.assertEqual(service.list_target_devices(), [])



if __name__ == "__main__":
    unittest.main()
