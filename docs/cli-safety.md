# CLI destructive-operation confirmation

The `create` and `backup` subcommands overwrite the entire selected target
device. The target is **not** a destination directory.

## Read-only check

```shell
sudo oyo-portable-system-cli create --target /dev/sdX --dry-run
```

`--dry-run` does not write partitions or filesystems. It checks the
source, target eligibility, and required capacity without granting permission
to erase the device. It is not evidence that the target is an intended USB:
verify its model, serial number, transport, and mount status independently.

## Explicit destructive confirmation

```shell
sudo oyo-portable-system-cli create --target /dev/sdX --yes
```

`--yes` acknowledges **permanent erasure of all data on the target**.
Without `--yes`, both non-dry-run `create` and `backup` exit with status
2 before constructing the controller or running the workflow. No interactive
terminal confirmation is implemented.

`--force` is retained solely for compatibility with older commands. It
produces a deprecation warning and is still refused for non-dry-run
operations unless `--yes` is also present. It does not substitute for `--yes` and does not disable
target-device, root-device, mount, swap, crypt mapper, identity, or other
safety checks. Do not rely on `--force` for any recovery operation.

The device path may change across reboots. Never infer an intended USB solely
from a remembered `/dev/sdX` path. Do not attempt a destructive operation
from the USB containing the running root filesystem.

## Release verification

- Ensure both non-dry-run `create` and `backup` without `--yes` return status 2.
- Ensure `--force` alone is also rejected for non-dry-run operations.
- Ensure `--dry-run` remains non-destructive without `--yes`.
- Ensure an explicitly authorized call still passes all workflow safety gates.

This confirmation gate does not establish that the `backup` feature has
passed end-to-end acceptance; its release support status must be decided
separately in Issue #36.
