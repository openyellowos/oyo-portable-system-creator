from __future__ import annotations

import json
import os
import shutil
import re
import stat
from pathlib import Path

from src.core.errors import AppError
from src.infra.command_runner import CommandRunner
from src.infra.logger import AppLogger

REQUIRED_COMMANDS = [
    "lsblk",
    "findmnt",
    "blkid",
    "parted",
    "partprobe",
    "dd",
    "udevadm",
    "mkfs.vfat",
    "mkfs.ext4",
    "mount",
    "umount",
    "swapoff",
    "systemd-inhibit",
    "chroot",
    "rsync",
    "grub-install",
    "update-initramfs",
]

ENCRYPTION_REQUIRED_COMMANDS = [
    "cryptsetup",
]


class DeviceService:
    def __init__(self, runner: CommandRunner, logger: AppLogger) -> None:
        self.runner = runner
        self.logger = logger

    def check_os(self) -> None:
        return None

    def check_root(self) -> None:
        if os.geteuid() != 0:
            raise AppError.translated("E121", "error.root_required")

    def check_required_commands(self, *, encryption_enabled: bool = False) -> None:
        required_commands = REQUIRED_COMMANDS[:]
        if encryption_enabled:
            required_commands.extend(ENCRYPTION_REQUIRED_COMMANDS)
        missing = [c for c in required_commands if shutil.which(c) is None]
        if missing:
            raise AppError.translated("E122", "error.required_commands_missing", commands=", ".join(missing))

    def list_target_devices(self) -> list[dict]:
        result = self.runner.run(
            ["lsblk", "--json", "-b", "-o", "NAME,PATH,TYPE,SIZE,RM,HOTPLUG,TRAN,VENDOR,MODEL,SERIAL"],
            check=True,
        )
        data = json.loads(result.stdout)
        devices = []
        root_disks = self._root_disk_paths()
        for item in data.get("blockdevices", []):
            if item.get("type") != "disk":
                continue
            path = item.get("path") or f"/dev/{item['name']}"
            if path in root_disks:
                continue
            # A hot-plug SATA disk or removable internal card is not a USB
            # drive. Neither RM nor HOTPLUG is proof of USB transport.
            if str(item.get("tran") or "").lower() == "usb":
                devices.append(item)
        return devices

    def validate_target_device(self, target_device: str) -> None:
        root_disks = self._root_disk_paths()
        if target_device in root_disks:
            raise AppError.translated("E203", "error.system_disk_not_allowed")
        candidates = self.list_target_devices()
        candidate_paths = {(d.get("path") or f"/dev/{d['name']}") for d in candidates}
        if target_device not in candidate_paths:
            raise AppError.translated("E201", "error.invalid_target_device")

    def target_device_identity(self, target_device: str) -> dict[str, int | None]:
        """Capture the selected block node identity for later destructive checks."""
        try:
            info = os.stat(target_device)
        except OSError as exc:
            raise AppError.translated("E201", "error.invalid_target_device") from exc
        if not stat.S_ISBLK(info.st_mode):
            raise AppError.translated("E201", "error.invalid_target_device")
        major, minor = os.major(info.st_rdev), os.minor(info.st_rdev)
        diskseq: int | None = None
        diskseq_path = Path("/sys/dev/block") / f"{major}:{minor}" / "diskseq"
        try:
            diskseq = int(diskseq_path.read_text(encoding="ascii").strip())
        except FileNotFoundError:
            # Older kernels may not expose diskseq; MAJ:MIN still detects
            # ordinary replacement and is checked against lsblk below.
            pass
        except (OSError, ValueError) as exc:
            raise AppError.translated(
                "E125", "error.mount_state_unknown", reason=f"could not read {diskseq_path}: {exc}"
            ) from exc
        return {"major": major, "minor": minor, "diskseq": diskseq}

    def estimate_required_bytes(self, copy_bytes: int) -> int:
        required = int(copy_bytes * 1.15) + (4 * 1024**3)
        self.logger.info(
            "容量見積: "
            f"copy={self._format_gib(copy_bytes)} "
            f"required={self._format_gib(required)}"
        )
        return required

    def check_capacity(self, target_device: str, required_bytes: int) -> None:
        size = self.get_device_size_bytes(target_device)
        self.logger.info(
            "容量確認: "
            f"target={target_device} "
            f"size={self._format_gib(size)} "
            f"required={self._format_gib(required_bytes)}"
        )
        if size < required_bytes:
            raise AppError.translated(
                "E202",
                "error.insufficient_capacity",
                required_bytes=required_bytes,
                device_bytes=size,
            )

    def get_device_size_bytes(self, target_device: str) -> int:
        result = self.runner.run(["lsblk", "--json", "-b", "-o", "PATH,SIZE"], check=True)
        data = json.loads(result.stdout)
        for item in data.get("blockdevices", []):
            path = item.get("path")
            if path == target_device:
                return int(item.get("size") or 0)
        raise AppError.translated("E201", "error.target_device_not_found", target_device=target_device)

    def _root_disk_paths(self) -> set[str]:
        """Resolve the mounted root through dm/LUKS/LVM to physical disks.

        A direct string comparison with findmnt SOURCE is unsafe for btrfs
        subvolumes (e.g. /dev/sda2[/@]) and /dev/mapper roots. When the root
        ancestry cannot be established, refuse to list or validate targets
        rather than risking a destructive operation.
        """
        result = self.runner.run(["findmnt", "-n", "-o", "SOURCE", "/"], check=True)
        root_source = result.stdout.strip()
        # findmnt appends a bracketed subvolume to some btrfs device sources.
        root_device = re.sub(r"\\[[^]]*\\]$", "", root_source)
        if not root_device.startswith("/dev/"):
            raise AppError.translated("E203", "error.system_disk_not_allowed")

        result = self.runner.run(
            ["lsblk", "--inverse", "--raw", "--noheadings", "--paths",
             "--output", "PATH,TYPE", root_device],
            check=True,
        )
        disks: set[str] = set()
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1] == "disk" and fields[0].startswith("/dev/"):
                disks.add(fields[0])
        if not disks:
            raise AppError.translated("E203", "error.system_disk_not_allowed")
        return disks

    @staticmethod
    def _format_gib(size_bytes: int) -> str:
        gib = size_bytes / (1024**3)
        return f"{gib:.1f} GiB"
