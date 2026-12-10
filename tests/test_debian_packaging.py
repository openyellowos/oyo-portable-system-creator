from __future__ import annotations

import re
import subprocess
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def direct_runtime_dependencies() -> set[str]:
    control = read("debian/control")
    package_section = control.split("Package: oyo-portable-system-creator\n", 1)[1]
    match = re.search(
        r"^Depends:\s*(.+(?:\n[ \t].+)*)",
        package_section,
        re.MULTILINE,
    )
    if match is None:
        raise AssertionError("binary package stanza has no Depends field")
    depends = " ".join(line.strip() for line in match.group(0).splitlines())
    return {
        item.strip().split(" ", 1)[0]
        for item in depends.split(":", 1)[1].split(",")
        if not item.strip().startswith("${")
    }


def recommended_runtime_dependencies() -> set[str]:
    control = read("debian/control")
    package_section = control.split("Package: oyo-portable-system-creator\n", 1)[1]
    recommends = re.search(r"^Recommends:\s*(.+)$", package_section, re.MULTILINE)
    if recommends is None:
        return set()
    return {item.strip().split(" ", 1)[0] for item in recommends.group(1).split(",")}


class DebianPackagingTests(unittest.TestCase):
    def test_source_definitions_are_preserved_and_old_payload_is_untracked(self):
        for path in (
            "debian/control",
            "debian/rules",
            "debian/install",
            "debian/changelog",
            "debian/source/format",
        ):
            self.assertTrue((ROOT / path).is_file(), path)

        tracked = subprocess.run(
            ["git", "ls-files", "debian/oyo-portable-system-creator"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.assertEqual(tracked, "")

    def test_ignore_matches_actual_generated_payload_path(self):
        patterns = read(".gitignore").splitlines()
        self.assertIn("debian/oyo-portable-system-creator/", patterns)
        self.assertNotIn("debian/oyo-portable-usb-creator/", patterns)

        result = subprocess.run(
            [
                "git",
                "check-ignore",
                "--no-index",
                "debian/oyo-portable-system-creator/usr/bin/oyo-portable-system-creator",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_runtime_tool_packages_are_declared_without_essential_tool_bloat(self):
        dependencies = direct_runtime_dependencies()
        required = {
            "python3-pyqt6",
            "pkexec",       # GUI privilege launcher
            "parted",       # parted and partprobe
            "dosfstools",   # mkfs.vfat
            "e2fsprogs",    # mkfs.ext4
            "systemd",      # systemd-inhibit
            "udev",         # udevadm
            "rsync",
            "grub-pc-bin",
            "grub-efi-amd64-bin",
            "grub2-common",
            "initramfs-tools",
        }
        self.assertTrue(required.issubset(dependencies), required - dependencies)
        # Encryption is optional; the recommendation's dependency closure includes cryptsetup.
        self.assertFalse({"cryptsetup", "cryptsetup-initramfs"} & dependencies)
        self.assertIn("cryptsetup-initramfs", recommended_runtime_dependencies())
        # Debian 13 Essential packages provide these; avoid redundant Depends.
        self.assertFalse({"coreutils", "util-linux"} & dependencies)

    def test_native_source_format_and_readme_instructions_agree(self):
        self.assertEqual(read("debian/source/format").strip(), "3.0 (native)")
        first_entry = read("debian/changelog").split("\n\n", 1)[0]
        version = re.search(r"\(([^)]+)\)", first_entry)
        self.assertIsNotNone(version)
        self.assertNotIn("-", version.group(1))

        readme = read("README.md")
        self.assertIn("3.0 (native)", readme)
        self.assertNotIn("0.1.0-1", readme)
        self.assertIn("dpkg-buildpackage", readme)
        self.assertRegex(readme.lower(), r"dch")
        self.assertIn(".dsc", readme)
        self.assertIn(".buildinfo", readme)
        self.assertIn(".changes", readme)
        self.assertIn("管理者", readme)
        self.assertIn(
            "[Debian 13ランタイム依存関係一覧](docs/debian-runtime-dependencies.md)",
            readme,
        )

        audit = read("docs/debian-runtime-dependencies.md")
        self.assertIn("grub2-common", audit)
        self.assertIn("initramfs-tools", audit)
        self.assertIn("baseline contents of open.Yellow.os", audit)

    def test_gui_launcher_is_installed_from_current_source_and_release_stays_artifact_only(self):
        install = read("debian/install")
        self.assertIn(
            "src/bin/oyo-portable-system-creator usr/bin/",
            install,
        )
        source_launcher = read("src/bin/oyo-portable-system-creator")
        self.assertIn("installed application at", source_launcher)
        self.assertIn("../share/oyo-portable-system-creator", source_launcher)
        self.assertIn("/usr/libexec/oyo-portable-system-creator-gui", source_launcher)

        helper = read("libexec/oyo-portable-system-creator-gui")
        self.assertIn('HELPER_PATH = Path("/usr/libexec/oyo-portable-system-creator-gui")', helper)
        self.assertIn('APP_ROOT = Path("/usr/share/oyo-portable-system-creator")', helper)
        self.assertIn('"-I"', helper)

        policy = read("packaging/jp.openyellowos.oyo-portable-system-creator.policy")
        policy_root = ET.fromstring(policy)
        action = policy_root.find("action")
        self.assertIsNotNone(action)
        annotations = {
            item.attrib["key"]: item.text
            for item in action.findall("annotate")
        }
        self.assertEqual(
            annotations.get("org.freedesktop.policykit.exec.path"),
            "/usr/libexec/oyo-portable-system-creator-gui",
        )
        self.assertEqual(annotations.get("org.freedesktop.policykit.exec.allow_gui"), "true")
        self.assertIn(
            "<annotate key=\"org.freedesktop.policykit.exec.path\">"
            "/usr/libexec/oyo-portable-system-creator-gui</annotate>",
            policy,
        )
        self.assertIn("<allow_any>no</allow_any>", policy)
        self.assertIn("<allow_inactive>no</allow_inactive>", policy)
        self.assertIn("<allow_active>auth_admin</allow_active>", policy)
        self.assertIn(
            "libexec/oyo-portable-system-creator-gui usr/libexec/", install
        )
        self.assertNotIn("usr/lib/policykit-1/", install)
        self.assertFalse((ROOT / "packaging/oyo-portable-system-creator").exists())
        self.assertIn("Polkit", read("docs/polkit-privilege-boundary.md"))

        workflow = read(".github/workflows/release-build.yml")
        self.assertIn(
            "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f",
            workflow,
        )
        self.assertNotRegex(workflow, r"(?i)gh\s+release\s+(create|upload|edit)")

    def test_release_package_metadata_matches_confirmed_values(self):
        control = read("debian/control")
        self.assertIn(
            "Maintainer: open.Yellow.os Team <solution92001@gmail.com>",
            control,
        )
        self.assertIn("Architecture: amd64", control)

        copyright_file = read("debian/copyright")
        self.assertIn("Source: https://github.com/openyellowos/oyo-portable-system-creator", copyright_file)
        self.assertIn("Copyright: 2026 open.Yellow.os", copyright_file)
        self.assertIn("License: MIT", copyright_file)
        self.assertIn("Permission is hereby granted", copyright_file)


if __name__ == "__main__":
    unittest.main()
