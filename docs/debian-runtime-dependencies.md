# Debian runtime command dependencies

This note maps commands used by the application to Debian 13 (trixie) packages and states what the package metadata does—and does not—guarantee. The application package is `Architecture: amd64`; its runtime `Depends` are in [`debian/control`](../debian/control#L8-L13).

## How to read the guarantee

- **Direct** means the package name is explicitly in `debian/control` `Depends`. When APT installs/configures this application package on Debian 13, it resolves those dependencies on the **host** system.
- **Transitive** means the executable's provider is reached through a dependency of one of those direct packages. The relationship is stated below; this is not a separate direct dependency in this repository's control file.
- **Recommended** means the package is named in `Recommends`, not `Depends`. APT normally installs recommendations unless configured otherwise; `--no-install-recommends` skips them, so they are not a hard dependency guarantee.
- **Essential** means Debian 13 marks the provider package `Essential: yes`, so it is part of a normally installed Debian base system. Essential status is not a substitute for declaring non-Essential dependencies.
- An installed package relationship guarantees package resolution, not that a daemon is running, a desktop authentication prompt is available, or a command succeeds against particular hardware.

The command list in [`src/services/device_service.py`](../src/services/device_service.py#L14-L36) is preflight-checked with `shutil.which`; `cryptsetup` is added to that check only when encryption is enabled ([lines 51–55](../src/services/device_service.py#L51-L55)). `grub-mkconfig` and `systemctl` are used elsewhere but are not in that preflight list.

## Command-to-provider mapping

| Command(s) | Debian 13 provider and relationship to this package | Necessity / optional-feature status |
|---|---|---|
| `pkexec` | **Direct:** `pkexec` (which depends on `polkitd` and its libraries). | Used by the GUI launcher when started by a non-root user; the launcher skips it when already root ([`src/bin/oyo-portable-system-creator`](../src/bin/oyo-portable-system-creator#L53-L66)). The package dependency supplies the executable, **not** a desktop PolicyKit authentication agent or a guarantee that an interactive prompt can be shown. |
| `parted`, `partprobe` | **Direct:** `parted` provides both executables. | `parted` creates the target GPT and partitions ([`src/services/partition_service.py`](../src/services/partition_service.py#L51-L59)). `partprobe` asks the kernel to reread the partition table and is invoked best-effort (`check=False`); despite that, the current startup command list checks for it unconditionally. These are part of the USB creation workflow, not a separately selectable feature. |
| `mkfs.vfat` | **Direct:** `dosfstools`. | Formats the EFI partition as FAT32 during USB creation ([`src/services/partition_service.py`](../src/services/partition_service.py#L224-L225)); required for the current workflow. |
| `mkfs.ext4` | **Direct:** `e2fsprogs`. | Formats the boot and root partitions ([`src/services/partition_service.py`](../src/services/partition_service.py#L224-L225), [`#L258`](../src/services/partition_service.py#L258)); required for the current workflow. |
| `rsync` | **Direct:** `rsync`. | Used for both copy estimation (dry run) and data copying ([`src/services/copy_service.py`](../src/services/copy_service.py#L167-L203)); required by the current copy/backup workflows. |
| `cryptsetup` | **Recommended optional chain, not Depends:** the application `Recommends: cryptsetup-initramfs`; in Debian 13, `cryptsetup-initramfs` depends on `cryptsetup`, and `cryptsetup` depends on `cryptsetup-bin`, which owns `/usr/sbin/cryptsetup`. | Optional **encryption feature**: the command check adds `cryptsetup` only when encryption is enabled ([`src/services/device_service.py`](../src/services/device_service.py#L34-L36), [`#L51-L55`](../src/services/device_service.py#L51-L55)); LUKS format/open and mapper cleanup are conditional ([`src/services/partition_service.py`](../src/services/partition_service.py#L226-L258), [`#L360-L362`](../src/services/partition_service.py#L360-L362)); encrypted-root config is written to `crypttab` ([`src/services/copy_service.py`](../src/services/copy_service.py#L262-L292)). APT normally installs the recommendation. With `--no-install-recommends`, install `cryptsetup-initramfs` explicitly (it pulls in `cryptsetup`) for the optional encryption support; at minimum, host-side LUKS creation requires `cryptsetup`. The encrypted target image must separately contain its own initramfs integration. Neither package is a direct `Depends`. |
| `grub-install` | **Direct:** `grub2-common` owns `/usr/sbin/grub-install`; `grub2-common` depends on `grub-common`. The package also directly depends on `grub-pc-bin` and `grub-efi-amd64-bin` for BIOS/EFI modules. | Required by boot setup for both BIOS and EFI modes, and run inside the target root ([`src/services/boot_service.py`](../src/services/boot_service.py#L45-L69)). Debian Depends guarantees the host package, not that the selected target root has the executable. |
| `grub-mkconfig` | **Transitive:** Debian 13 `grub-common` owns `/usr/sbin/grub-mkconfig`; both directly declared GRUB binary packages depend on `grub-common`. | Regenerates the target system's GRUB configuration ([`src/services/boot_service.py`](../src/services/boot_service.py#L93-L105)). Required during boot configuration, but not included in the host command preflight list. The host package chain still says nothing about whether the selected target root contains it. |
| `update-initramfs` | **Direct:** `initramfs-tools` owns `/usr/sbin/update-initramfs` and provides the virtual package `linux-initramfs-tool`. Separately, the recommended `cryptsetup-initramfs` package Depends on `initramfs-tools (>= 0.137)` **or** `linux-initramfs-tool`; that alternative relationship may also pull an initramfs-tool provider transitively. | The command is preflight-checked and run to update the target initramfs ([`src/services/device_service.py`](../src/services/device_service.py#L14-L32), [`src/services/boot_service.py`](../src/services/boot_service.py#L77-L91)). The new direct Depends guarantees the host package, not the presence of this path in the selected target image. |
| `lsblk`, `findmnt`, `blkid` | **Essential:** Debian 13 package `util-linux` (`Essential: yes`) provides these commands. | Used to inspect block devices, filesystems, and UUIDs; these are fundamental to the workflows ([`src/services/device_service.py`](../src/services/device_service.py#L14-L18), [`src/services/copy_service.py`](../src/services/copy_service.py#L150-L157), [`src/core/workflow.py`](../src/core/workflow.py#L350-L359)). |
| `mount`, `umount`, `swapoff` | Debian 13 package `mount` (source package `util-linux`) provides these commands. `mount` is not itself marked Essential in Debian 13, but the directly declared `systemd` package Depends on `mount`, so this package is in the app's **transitive Depends closure**. | Mounting and cleanup are core to partition/copy workflows; `swapoff` is used when releasing target-device resources ([`src/services/partition_service.py`](../src/services/partition_service.py#L264-L295), [`#L339-L365`](../src/services/partition_service.py#L339-L365), [`src/infra/chroot.py`](../src/infra/chroot.py#L22-L38)). |
| `chroot`, `dd` | **Essential:** Debian 13 package `coreutils` (`Essential: yes`) provides these commands. | `dd` clears the beginning of the selected target device ([`src/services/partition_service.py`](../src/services/partition_service.py#L203-L204)); `chroot` runs boot commands against the mounted target system ([`src/infra/chroot.py`](../src/infra/chroot.py#L22-L28)). Both are part of the current workflow. |
| `udevadm` | **Direct:** `udev`. | `udevadm settle` is called after partition cleanup to wait for device events ([`src/services/partition_service.py`](../src/services/partition_service.py#L360-L365)); required by the current command preflight list. |
| `systemd-inhibit` | **Direct:** `systemd`. | Used during USB creation to hold sleep/idle inhibitors ([`src/infra/suspend_inhibitor.py`](../src/infra/suspend_inhibitor.py#L51-L78)); required by command preflight. The `systemd` package guarantees the binary, not that logind or the relevant system service is operational in a given environment. |
| `systemctl` | **Direct:** `systemd`. | Written into the generated first-boot script to disable its service ([`src/services/firstboot_service.py`](../src/services/firstboot_service.py#L18-L35)). It runs on the created system at first boot, not as part of the host-side command preflight. |

## Host dependencies are not target-image dependencies

The Debian `Depends` and `Recommends` above apply to the computer on which the application package is installed. Boot setup invokes `/usr/sbin/grub-install`, `/usr/sbin/update-initramfs`, and `/usr/sbin/grub-mkconfig` **inside** the selected source system's mounted root via `chroot` ([`src/services/boot_service.py`](../src/services/boot_service.py#L45-L105), [`src/infra/chroot.py`](../src/infra/chroot.py#L22-L28)). The generated first-boot script likewise runs `systemctl` in the created system ([`src/services/firstboot_service.py`](../src/services/firstboot_service.py#L18-L35)). The target chroot's available commands and packages can therefore depend on the selected source image and its contents; host-side `Depends` and `Recommends` do not install packages or hooks into that image. In particular, an encrypted target needs cryptsetup/initramfs support in the target image (including the relevant initramfs integration), not merely the host's recommended packages.

Before creating an encrypted USB, `DeviceService.check_encrypted_source_support` checks
the **source root filesystem** (the system that will be copied), requiring the
Debian 13 cryptroot hook, `scripts/local-top/cryptroot`, the cryptsetup
initramfs configuration hook, `/usr/sbin/cryptsetup`, and
`/usr/sbin/update-initramfs`. Executable components must carry an execute
mode bit; the stored mode is checked instead of mount executability so a
source root mounted `noexec` is not rejected. Missing or non-executable
components cause E122 **before any target partitioning**. See the official
[Debian 13 cryptsetup-initramfs file list](https://packages.debian.org/trixie/all/cryptsetup-initramfs/filelist).
This check verifies necessary files only; it does not prove that every kernel,
initramfs, firmware combination or non-standard source image will boot.

This mapping describes Debian 13 package metadata and repository declarations only. The baseline contents of open.Yellow.os, including its host command set, installed authentication agent, and each source image's chroot contents, have **not** been verified here. Do not infer GUI agent availability from the `pkexec` dependency alone.

## Debian 13 relationships referenced

The package names and relationships above reflect Debian 13 (trixie) package metadata. Key chains are:

- `cryptsetup-initramfs` is an application `Recommends` and Depends on `cryptsetup`; `cryptsetup` Depends on `cryptsetup-bin` (provider of `/usr/sbin/cryptsetup`). These are optional encryption support, not direct application Depends.
- `grub-pc-bin` → `grub-common`; `grub-efi-amd64-bin` → `grub-common` and `grub-efi-amd64-unsigned`; direct `grub2-common` → `grub-common` and owns `grub-install`. `grub-mkconfig` is owned by `grub-common`.
- Direct `initramfs-tools` owns `update-initramfs` and provides `linux-initramfs-tool`. Separately, the recommended `cryptsetup-initramfs` package Depends on `initramfs-tools (>= 0.137) | linux-initramfs-tool`.
- `systemd` → `mount`; `mount` provides `mount`, `umount`, `swapon`, and `swapoff`.
- `util-linux` and `coreutils` are `Essential: yes` in Debian 13; `mount` is not Essential.

The package relationships can be checked against the Debian 13 package index or with `apt-cache show <package>` on a Debian 13 system. File ownership on an installed Debian system can be checked with `dpkg-query -S /path/to/command`.
