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
    def __init__(
        self,
        runner: CommandRunner,
        logger: AppLogger,
        *,
        btrfs_sysfs_root: Path | None = None,
        dev_root: Path | None = None,
    ) -> None:
        self.runner = runner
        self.logger = logger
        self.btrfs_sysfs_root = btrfs_sysfs_root or Path("/sys/fs/btrfs")
        self.dev_root = dev_root or Path("/dev")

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

    def check_encrypted_source_support(self, source_path: str) -> None:
        """Require Debian 13 cryptsetup/initramfs integration in the source root.

        Host package dependencies do not guarantee that the source system,
        which is copied into the target, can unlock a LUKS2 root at boot.
        Perform this read-only check before partitioning the USB device.
        """
        root = Path(source_path)
        # These files are shipped by cryptsetup-initramfs on Debian 13.
        # Their presence is necessary, not a blanket bootability guarantee.
        required_files = [
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/share/initramfs-tools/conf-hooks.d/cryptsetup",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        ]
        executable_files = {
            "usr/share/initramfs-tools/hooks/cryptroot",
            "usr/share/initramfs-tools/scripts/local-top/cryptroot",
            "usr/sbin/cryptsetup",
            "usr/sbin/update-initramfs",
        }
        problems: list[str] = []
        for part in required_files:
            path = root / part
            if not path.is_file():
                problems.append(f"missing {part}")
                continue
            if part not in executable_files:
                continue
            try:
                mode = path.stat().st_mode
            except OSError as exc:
                problems.append(f"cannot inspect {part}: {exc}")
                continue
            # Check the stored mode, not os.access(): a source root mounted
            # noexec must not be rejected when the copied target will be exec.
            if not stat.S_IMODE(mode) & 0o111:
                problems.append(f"not executable {part}")
        if problems:
            raise AppError.translated(
                "E122",
                "error.encrypted_source_unsupported",
                problems="; ".join(problems),
            )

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
        """Resolve the mounted root to every physical disk it depends on.

        btrfs can span multiple devices without a block-layer parent
        relationship. In addition to the block ancestry, use the kernel's
        btrfs FSID device list so every member disk is excluded. When any
        member cannot be resolved, fail closed instead of guessing.
        """
        result = self.runner.run(
            ["findmnt", "-n", "-o", "SOURCE,FSTYPE,UUID", "/"],
            check=False,
        )
        if getattr(result, "returncode", 0) != 0:
            raise self._root_unresolved("could not inspect the mounted root")
        fields = (result.stdout or "").strip().rsplit(None, 2)
        if len(fields) != 3:
            raise self._root_unresolved("unexpected findmnt output")
        root_source, fstype, fs_uuid = fields
        # findmnt appends a bracketed subvolume to some btrfs device sources.
        root_device = re.sub(r"\[[^]]*\]$", "", root_source)
        if not root_device.startswith("/dev/"):
            raise self._root_unresolved("the mounted root is not a block device")

        if fstype.strip().lower() == "btrfs":
            return self._btrfs_root_disk_paths(fs_uuid)
        return self._block_ancestor_disks(Path(root_device))

    @staticmethod
    def _root_unresolved(reason: str) -> AppError:
        return AppError.translated(
            "E203", "error.root_device_unresolved", reason=reason
        )

    def _btrfs_root_disk_paths(self, fs_uuid: str) -> set[str]:
        fsid = fs_uuid.strip().lower()
        if not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
            fsid,
        ):
            raise self._root_unresolved("btrfs FSID is unavailable or invalid")
        devices_dir = self.btrfs_sysfs_root / fsid / "devices"
        try:
            names = sorted(entry.name for entry in devices_dir.iterdir())
        except OSError as exc:
            raise self._root_unresolved(
                f"btrfs device list is unavailable: {exc}"
            ) from exc
        if not names:
            raise self._root_unresolved("btrfs reports no member devices")

        devinfo = self.btrfs_sysfs_root / fsid / "devinfo"
        try:
            devinfo_entries = list(devinfo.iterdir())
        except OSError as exc:
            raise self._root_unresolved(
                f"btrfs device metadata is unavailable: {exc}"
            ) from exc
        if not devinfo_entries or any(not entry.is_dir() for entry in devinfo_entries):
            raise self._root_unresolved("btrfs device metadata is incomplete")
        for entry in devinfo_entries:
            flag = entry / "missing"
            if not flag.is_file():
                raise self._root_unresolved(
                    f"btrfs device metadata is incomplete: {entry.name}"
                )
            try:
                value = flag.read_text(encoding="ascii").strip()
            except OSError as exc:
                raise self._root_unresolved(
                    f"could not inspect btrfs member state: {exc}"
                ) from exc
            if value not in {"0", "1"}:
                raise self._root_unresolved(
                    f"unexpected btrfs member state: {entry.name}={value!r}"
                )
            if value != "0":
                raise self._root_unresolved(
                    f"btrfs member is missing: {entry.name}"
                )
        if len(names) != len(devinfo_entries):
            raise self._root_unresolved(
                "btrfs device list and devinfo disagree"
            )

        disks: set[str] = set()
        for name in names:
            if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name in {".", ".."}:
                raise self._root_unresolved(f"unsafe btrfs member name: {name}")
            member = self.dev_root / name
            if not member.exists():
                raise self._root_unresolved(f"btrfs member is not present: {member}")
            disks.update(self._block_ancestor_disks(member))
        if not disks:
            raise self._root_unresolved("btrfs member disks could not be resolved")
        return disks

    def _block_ancestor_disks(self, device: Path) -> set[str]:
        result = self.runner.run(
            ["lsblk", "--inverse", "--raw", "--noheadings", "--paths",
             "--output", "PATH,TYPE", str(device)],
            check=False,
        )
        if getattr(result, "returncode", 0) != 0:
            raise self._root_unresolved(
                f"could not inspect block ancestry for {device}"
            )
        disks: set[str] = set()
        for line in (result.stdout or "").splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1] == "disk" and fields[0].startswith("/dev/"):
                disks.add(fields[0])
        if not disks:
            raise self._root_unresolved(f"no physical disk found for {device}")
        return disks

    @staticmethod
    def _format_gib(size_bytes: int) -> str:
        gib = size_bytes / (1024**3)
        return f"{gib:.1f} GiB"
