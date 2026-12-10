import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from release_pipeline import (
    BUILD_PACKAGES,
    PipelineError,
    _download_artifact,
    attach_comparison,
    changelog_build_date,
    check_collisions,
    compare_bundles,
    create_rc_attestation,
    environment_record,
    extract_zip_safely,
    finalize_decision,
    parse_tag_metadata,
    record_requirements,
    validate_tag_identity,
    validate_environment_record,
    verify_and_fetch_rc,
    verify_accepted_rc_binding,
    version_from_changelog,
    write_tag_identity,
)


PACKAGE = "oyo-portable-system-creator"
VERSION = "2.3.4"
COMMIT = "a" * 40
COMMIT_B = "b" * 40


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_deb(path, *, postinst="#!/bin/sh\nexit 0\n", payload="expected\n"):
    root = path.parent.parent / (path.stem + "-root")
    control = root / "DEBIAN"
    control.mkdir(parents=True)
    (control / "control").write_text(
        f"Package: {PACKAGE}\nVersion: {VERSION}\nArchitecture: amd64\nMaintainer: Test <test@example.invalid>\nDescription: fixture\n",
        encoding="utf-8",
    )
    script = control / "postinst"
    script.write_text(postinst, encoding="utf-8")
    script.chmod(0o755)
    content = root / "usr/share/fixture"
    content.parent.mkdir(parents=True)
    content.write_text(payload, encoding="utf-8")
    subprocess.run(["dpkg-deb", "--build", str(root), str(path)], check=True, capture_output=True)


def make_bundle(root: Path, *, postinst="#!/bin/sh\nexit 0\n", payload="expected\n", build_date="2026-12-10 00:00:00 UTC", fingerprint="1" * 64, commit=COMMIT, version=VERSION, kernel="6.8.0-test", sde=1796942700, changelog_date="Fri, 11 Dec 2026 07:45:00 +0900", sde_source="debian/changelog"):
    root.mkdir(parents=True, exist_ok=True)
    assets = root / "assets"
    assets.mkdir()
    deb = assets / f"{PACKAGE}_{version}_amd64.deb"
    make_deb(deb, postinst=postinst, payload=payload)
    (assets / f"{PACKAGE}_{version}_amd64.changes").write_text(
        f"Format: 1.8\nSource: {PACKAGE}\nVersion: {version}\nArchitecture: source amd64\nDistribution: unstable\nBuild-Date: {build_date}\n",
        encoding="utf-8",
    )
    (assets / f"{PACKAGE}_{version}_amd64.buildinfo").write_text(
        f"Format: 1.0\nSource: {PACKAGE}\nVersion: {version}\nArchitecture: amd64\nBuild-Date: {build_date}\n",
        encoding="utf-8",
    )
    (assets / f"{PACKAGE}_{version}.dsc").write_text(
        f"Format: 3.0 (native)\nSource: {PACKAGE}\nVersion: {version}\n",
        encoding="utf-8",
    )
    (assets / f"{PACKAGE}_{version}.tar.xz").write_bytes(b"source bytes\n")
    packages = {name: "13.14.1" for name in BUILD_PACKAGES}
    if fingerprint != "1" * 64:
        packages["debhelper"] = "13.14.2"
    comparable = {
        "runner_label": "ubuntu-24.04", "runner_image_os": "ubuntu24", "runner_image_version": "image-1",
        "os_release": {"ID": "ubuntu", "VERSION_ID": "24.04"}, "architecture": "X64",
        "packages": packages, "common_workflow_sha256": "e" * 64,
        "workflow_source_sha": commit,
    }
    actual_fingerprint = hashlib.sha256(json.dumps(comparable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    env = {
        "schema": 1,
        "comparable": comparable,
        "fingerprint_sha256": actual_fingerprint,
        "diagnostics": {"kernel_release": kernel},
        "build": {
            "source_date_epoch": sde,
            "source_date_epoch_source": sde_source,
            "changelog_date": changelog_date,
        },
        "execution": {"commit": commit, "run_id": 234, "run_attempt": 1, "built_at_utc": "2026-12-10T00:00:00+00:00", "workflow_ref": "owner/repo/.github/workflows/build.yml@refs/heads/main", "workflow_sha": commit},
    }
    env_path = root / "environment.json"
    env_path.write_text(json.dumps(env, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    records = [{"name": path.name, "size": path.stat().st_size, "sha256": digest(path)} for path in sorted(assets.iterdir())]
    deb_identity = {"package": PACKAGE, "version": version, "architecture": "amd64"}
    manifest = {
        "schema": 2,
        "package": PACKAGE,
        "version": version,
        "tag": f"v{version}",
        "commit": commit,
        "architecture": deb_identity["architecture"],
        "assets": records,
        "environment": env,
        "environment_record": {"name": "environment.json", "size": env_path.stat().st_size, "sha256": digest(env_path)},
        "execution": env["execution"],
    }
    (root / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return root


class ReleasePipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_changelog_version_uses_native_source_and_stable_semver(self):
        debian = self.root / "debian"
        (debian / "source").mkdir(parents=True)
        (debian / "source/format").write_text("3.0 (native)\n")
        changelog = debian / "changelog"
        changelog.write_text(f"{PACKAGE} ({VERSION}) unstable; urgency=medium\n\n  * fixture\n")
        self.assertEqual(version_from_changelog(changelog), (VERSION, "v" + VERSION))
        changelog.write_text(f"{PACKAGE} (1:2.3.4-1) unstable; urgency=medium\n")
        with self.assertRaises(PipelineError):
            version_from_changelog(changelog)

    def test_non_native_source_format_is_rejected(self):
        debian = self.root / "debian"
        (debian / "source").mkdir(parents=True)
        (debian / "source/format").write_text("3.0 (quilt)\n")
        changelog = debian / "changelog"
        changelog.write_text(f"{PACKAGE} ({VERSION}) unstable; urgency=medium\n")
        with self.assertRaisesRegex(PipelineError, "native"):
            version_from_changelog(changelog)

    def test_changelog_date_must_be_past_and_malformed_dates_hold(self):
        debian = self.root / "debian"
        (debian / "source").mkdir(parents=True)
        (debian / "source/format").write_text("3.0 (native)\n")
        changelog = debian / "changelog"
        changelog.write_text(
            f"{PACKAGE} ({VERSION}) unstable; urgency=medium\n\n  * fixture\n\n"
            " -- t <t@example.invalid>  Fri, 11 Dec 2026 07:45:00 +0900\n"
        )
        # Fixed upper bound: the test must not depend on the wall clock.
        record = changelog_build_date(changelog, now=4102444800)
        self.assertGreater(record["timestamp"], 0)
        self.assertEqual(record["source"], "debian/changelog")
        self.assertEqual(record["date"], "Fri, 11 Dec 2026 07:45:00 +0900")
        self.assertEqual(changelog_build_date(changelog, now=record["timestamp"])["timestamp"], record["timestamp"])
        self.assertEqual(changelog_build_date(changelog, now=record["timestamp"] + 3600)["timestamp"], record["timestamp"])
        with self.assertRaisesRegex(PipelineError, "future"):
            changelog_build_date(changelog, now=record["timestamp"] - 1)
        changelog.write_text(
            f"{PACKAGE} ({VERSION}) unstable; urgency=medium\n\n  * fixture\n\n -- broken trailer\n"
        )
        with self.assertRaisesRegex(PipelineError, "missing or malformed"):
            changelog_build_date(changelog)

    def test_tag_metadata_validates_schema_and_values(self):
        data = {
            "schema": 1, "version": VERSION, "commit": COMMIT,
            "run_id": 123, "run_attempt": 1, "artifact_id": 456,
            "manifest_sha256": "c" * 64, "deb_sha256": "d" * 64,
        }
        message = "Release candidate\n\nPSC-Release-Metadata:\n" + json.dumps(data)
        self.assertEqual(parse_tag_metadata(message), data)
        with self.assertRaisesRegex(PipelineError, "exactly one"):
            parse_tag_metadata(message + "\nPSC-Release-Metadata:\n{}")
        with self.assertRaisesRegex(PipelineError, "fields differ"):
            parse_tag_metadata("PSC-Release-Metadata:\n{}")

    def test_tag_metadata_duplicate_keys_invalid_sha_and_command_text_are_data(self):
        valid = json.dumps({
            "schema": 1, "version": VERSION, "commit": COMMIT, "run_id": 1,
            "run_attempt": 1, "artifact_id": 2, "manifest_sha256": "a" * 64,
            "deb_sha256": "b" * 64,
        })
        duplicate = valid[:-1] + ',"schema":1}'
        with self.assertRaisesRegex(PipelineError, "duplicate"):
            parse_tag_metadata("PSC-Release-Metadata:\n" + duplicate)
        invalid = json.loads(valid)
        invalid["deb_sha256"] = "$(touch /tmp/pwned)"
        with self.assertRaisesRegex(PipelineError, "SHA-256"):
            parse_tag_metadata("PSC-Release-Metadata:\n" + json.dumps(invalid))
        self.assertFalse(Path("/tmp/pwned").exists())

    def test_tag_commit_and_version_must_match_rc_metadata(self):
        metadata = {
            "schema": 1, "version": VERSION, "commit": COMMIT,
            "run_id": 123, "run_attempt": 1, "artifact_id": 456,
            "manifest_sha256": "c" * 64, "deb_sha256": "d" * 64,
        }
        path = self.root / "metadata.json"
        path.write_text(json.dumps(metadata))
        self.assertEqual(validate_tag_identity(path, tag=f"v{VERSION}", commit=COMMIT), metadata)
        with self.assertRaisesRegex(PipelineError, "tag name/target"):
            validate_tag_identity(path, tag="v9.9.9", commit=COMMIT)
        with self.assertRaisesRegex(PipelineError, "tag name/target"):
            validate_tag_identity(path, tag=f"v{VERSION}", commit=COMMIT_B)

    def test_collision_gate_checks_git_tags_and_releases_fail_closed(self):
        check_collisions(VERSION, mode="pre-tag", git_tags=["refs/tags/v2.3.3"], release_tags=[])
        with self.assertRaisesRegex(PipelineError, "Git tag version collision"):
            check_collisions(VERSION, mode="pre-tag", git_tags=["refs/tags/v2.3.4"], release_tags=[])
        check_collisions(VERSION, mode="tag-build", current_tag=f"v{VERSION}", git_tags=[f"refs/tags/v{VERSION}"], release_tags=[])
        with self.assertRaisesRegex(PipelineError, "GitHub Release"):
            check_collisions(VERSION, mode="tag-build", current_tag=f"v{VERSION}", git_tags=[f"refs/tags/v{VERSION}"], release_tags=[f"v{VERSION}"])
        with self.assertRaises(PipelineError):
            check_collisions(VERSION, mode="tag-build", current_tag="v2.3.3", git_tags=[], release_tags=[])

    def test_environment_fingerprint_is_normalized_and_excludes_execution_fields(self):
        packages = {name: f"1.0-{i}" for i, name in enumerate(BUILD_PACKAGES)}
        env = {"RUNNER_LABEL": "ubuntu-24.04", "ImageOS": "ubuntu24", "ImageVersion": "img-1", "RUNNER_ARCH": "X64", "GITHUB_SHA": COMMIT, "GITHUB_RUN_ID": "10", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_WORKFLOW_SHA": COMMIT, "SOURCE_DATE_EPOCH": "1796916000", "PSC_CHANGELOG_DATE": "Fri, 11 Dec 2026 07:45:00 +0900"}
        workflow = self.root / "release-build.yml"
        workflow.write_text("version one\n")
        first = environment_record(workflow_path=workflow, packages=packages, env=env)
        env2 = {**env, "GITHUB_RUN_ID": "11", "GITHUB_RUN_ATTEMPT": "2"}
        second = environment_record(workflow_path=workflow, packages=dict(reversed(list(packages.items()))), env=env2)
        self.assertEqual(first["fingerprint_sha256"], second["fingerprint_sha256"])
        self.assertNotEqual(first["execution"]["run_id"], second["execution"]["run_id"])
        changed = {**packages, "dh-python": "different"}
        third = environment_record(workflow_path=workflow, packages=changed, env=env)
        self.assertNotEqual(first["fingerprint_sha256"], third["fingerprint_sha256"])
        workflow.write_text("version two\n")
        fourth = environment_record(workflow_path=workflow, packages=packages, env=env)
        self.assertNotEqual(first["fingerprint_sha256"], fourth["fingerprint_sha256"])
        with self.assertRaisesRegex(PipelineError, "workflow source differs"):
            environment_record(workflow_path=workflow, packages=packages, env={**env, "GITHUB_WORKFLOW_SHA": COMMIT_B})

    def test_missing_runner_image_or_dependency_is_rejected(self):
        packages = {name: "1" for name in BUILD_PACKAGES}
        env = {"RUNNER_LABEL": "ubuntu-24.04", "ImageOS": "ubuntu24", "RUNNER_ARCH": "X64", "GITHUB_WORKFLOW_SHA": COMMIT}
        with self.assertRaisesRegex(PipelineError, "image identity"):
            environment_record(workflow_path=Path(__file__), packages=packages, env=env)
        with self.assertRaisesRegex(PipelineError, "missing build package"):
            environment_record(workflow_path=Path(__file__), packages={}, env=env)

    def test_source_date_epoch_is_recorded_from_the_changelog_and_required(self):
        packages = {name: "1" for name in BUILD_PACKAGES}
        env = {
            "RUNNER_LABEL": "ubuntu-24.04", "ImageOS": "ubuntu24", "ImageVersion": "img-1",
            "RUNNER_ARCH": "X64", "GITHUB_WORKFLOW_SHA": COMMIT, "GITHUB_SHA": COMMIT,
            "SOURCE_DATE_EPOCH": "1796939100", "PSC_CHANGELOG_DATE": "Fri, 11 Dec 2026 07:45:00 +0900",
        }
        record = environment_record(workflow_path=Path(__file__), packages=packages, env=env)
        self.assertEqual(record["build"]["source_date_epoch"], 1796939100)
        self.assertEqual(record["build"]["source_date_epoch_source"], "debian/changelog")
        self.assertEqual(record["build"]["changelog_date"], "Fri, 11 Dec 2026 07:45:00 +0900")
        self.assertNotIn("kernel_release", record["comparable"])
        self.assertEqual(record["diagnostics"]["kernel_release"], platform.release())
        with self.assertRaisesRegex(PipelineError, "SOURCE_DATE_EPOCH"):
            environment_record(
                workflow_path=Path(__file__), packages=packages,
                env={key: value for key, value in env.items() if key != "SOURCE_DATE_EPOCH"},
            )

    def test_kernel_difference_is_diagnostic_not_a_fingerprint_mismatch(self):
        left = make_bundle(self.root / "left", kernel="7.0.0-1020-azure")
        right = make_bundle(self.root / "right", kernel="7.0.0-1018-aws")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "PASS")
        self.assertEqual(report["environment"]["equal"], True)
        self.assertNotIn("environment fingerprint mismatch", report["reasons"])
        diff = report["environment_diagnostics_differences"]["kernel_release"]
        self.assertEqual(diff["left"], "7.0.0-1020-azure")
        self.assertEqual(diff["right"], "7.0.0-1018-aws")
        text = (self.root / "comparison/comparison.md").read_text(encoding="utf-8")
        self.assertIn("Environment diagnostics", text)
        self.assertIn("7.0.0-1018-aws", text)

    def test_kernel_difference_does_not_excuse_a_different_deb(self):
        left = make_bundle(self.root / "left", kernel="7.0.0-1020-azure")
        right = make_bundle(self.root / "right", kernel="7.0.0-1018-aws", payload="changed\n")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        self.assertIn("deb SHA-256 mismatch", report["reasons"])

    def test_missing_kernel_diagnostic_or_build_record_fails_validation(self):
        bundle = make_bundle(self.root / "bundle")
        record = json.loads((bundle / "environment.json").read_text())
        record.pop("diagnostics")
        with self.assertRaisesRegex(PipelineError, "kernel release"):
            validate_environment_record(record)
        record = json.loads((bundle / "environment.json").read_text())
        record["diagnostics"]["kernel_release"] = ""
        with self.assertRaisesRegex(PipelineError, "kernel release"):
            validate_environment_record(record)
        record = json.loads((bundle / "environment.json").read_text())
        record["build"].pop("source_date_epoch")
        with self.assertRaisesRegex(PipelineError, "SOURCE_DATE_EPOCH"):
            validate_environment_record(record)

    def test_source_date_epoch_must_match_between_the_two_builds(self):
        left = make_bundle(self.root / "left")
        same = make_bundle(self.root / "right")
        passing = compare_bundles(left, same, output_dir=self.root / "comparison-pass")
        self.assertEqual(passing["decision"], "PASS")
        self.assertTrue(passing["source_date_epoch"]["equal"])
        self.assertEqual(passing["source_date_epoch"]["left"], 1796942700)
        self.assertEqual(passing["source_date_epoch"]["source"]["left"], "debian/changelog")
        self.assertIn("SOURCE_DATE_EPOCH", (self.root / "comparison-pass/comparison.md").read_text(encoding="utf-8"))
        other = make_bundle(
            self.root / "right-other", sde=1796942701, changelog_date="Fri, 11 Dec 2026 07:45:01 +0900"
        )
        report = compare_bundles(left, other, output_dir=self.root / "comparison-hold")
        self.assertEqual(report["decision"], "HOLD")
        self.assertIn("SOURCE_DATE_EPOCH mismatch", " ".join(report["reasons"]))
        self.assertFalse(report["source_date_epoch"]["equal"])

    def test_build_epoch_record_requires_date_source_and_consistency(self):
        mutations = (
            (lambda build: build.pop("changelog_date"), "changelog date is missing"),
            (lambda build: build.__setitem__("changelog_date", "not a date"), "RFC 2822"),
            (lambda build: build.__setitem__("changelog_date", "Fri, 11 Dec 2026 07:45:01 +0900"), "inconsistent"),
            (lambda build: build.__setitem__("source_date_epoch_source", "wall clock"), "source is"),
            (lambda build: build.__setitem__("source_date_epoch", 0), "SOURCE_DATE_EPOCH"),
        )
        for index, (mutate, message) in enumerate(mutations):
            bundle = make_bundle(self.root / f"epoch-bundle-{index}")
            record = json.loads((bundle / "environment.json").read_text())
            mutate(record["build"])
            with self.assertRaisesRegex(PipelineError, message):
                validate_environment_record(record)

    def test_environment_records_with_distinct_execution_ids_are_outside_native_source_archive(self):
        """Fresh run identity is not staged into the source tree before dpkg-source runs."""
        records = self.root / "runner-temp"
        records.mkdir()
        first = records / "environment-a.json"
        second = records / "environment-b.json"
        first.write_text('{"built_at_utc":"2026-12-10T00:00:00Z","run_id":1}\n')
        second.write_text('{"built_at_utc":"2026-12-11T00:00:00Z","run_id":2}\n')
        archives = []
        for name, record in (("one", first), ("two", second)):
            source = self.root / name / f"{PACKAGE}-1.0"
            debian = source / "debian"
            (debian / "source").mkdir(parents=True)
            (debian / "source/format").write_text("3.0 (native)\n")
            (debian / "changelog").write_text(f"{PACKAGE} (1.0) unstable; urgency=medium\n\n  * fixture\n")
            (debian / "control").write_text(
                f"Source: {PACKAGE}\nSection: misc\nPriority: optional\nMaintainer: Test <test@example.invalid>\nStandards-Version: 4.6.2\n\nPackage: {PACKAGE}\nArchitecture: all\nDescription: fixture\n"
            )
            rules = debian / "rules"
            rules.write_text("#!/usr/bin/make -f\n%:\n\tdh $@\n")
            rules.chmod(0o755)
            (source / "README").write_text("stable source content\n")
            # Execution-specific evidence stays beside the source checkout, not in it.
            self.assertTrue(record.is_file())
            self.assertFalse((source / "release-bundle").exists())
            result = subprocess.run(["dpkg-source", "-b", str(source)], cwd=source.parent, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            archive = next(source.parent.glob("*.tar.xz"))
            archives.append(archive)
        import tarfile
        for archive in archives:
            with tarfile.open(archive, "r:xz") as tar:
                names = tar.getnames()
            self.assertFalse(any("release-bundle/environment.json" in name for name in names))

    def test_independent_identical_builds_pass_and_dynamic_build_dates_are_reported(self):
        left = make_bundle(self.root / "left", build_date="2026-12-10 00:00:00 UTC")
        right = make_bundle(self.root / "right", build_date="2026-12-11 00:00:00 UTC")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "PASS")
        self.assertTrue(any(name.endswith(".buildinfo") for name in report["package_metadata_text_diffs"]))
        self.assertTrue(report["human_review_required"])
        self.assertTrue((self.root / "comparison/comparison.md").is_file())

    def test_environment_mismatch_is_hold_with_field_diagnostics(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right", fingerprint="2" * 64)
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        self.assertIn("environment fingerprint mismatch", report["reasons"])
        self.assertIn("environment_differences", report)

    def test_maintainer_script_diff_is_a_hold_with_unified_diff(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right", postinst="#!/bin/sh\necho changed\n")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        diffs = report["package_file_differences"]
        postinst = next(record for record in diffs if record["path"] == "postinst")
        self.assertEqual(postinst["kind"], "maintainer-script-or-package-metadata")
        self.assertIn("echo changed", postinst["unified_diff"])

    def test_accepted_rc_must_be_bound_to_attested_build_bundle(self):
        accepted = make_bundle(self.root / "accepted")
        build_a = make_bundle(self.root / "build-a")
        verify_accepted_rc_binding(accepted, build_a, output_dir=self.root / "binding-pass")

        manifest_path = accepted / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        deb_record = next(item for item in manifest["assets"] if item["name"].endswith(".deb"))
        (accepted / "assets" / deb_record["name"]).write_bytes(b"different accepted deb")
        deb_path = accepted / "assets" / deb_record["name"]
        deb_record["size"] = deb_path.stat().st_size
        deb_record["sha256"] = digest(deb_path)
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with self.assertRaisesRegex(PipelineError, "manifest is not the attested first-build"):
            verify_accepted_rc_binding(accepted, build_a, output_dir=self.root / "binding-fail")

    def test_manifest_and_environment_execution_identity_must_agree(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right")
        manifest_path = right / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["execution"]["run_id"] = 999
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        report = compare_bundles(left, right, output_dir=self.root / "comparison-execution")
        self.assertEqual(report["decision"], "HOLD")
        self.assertTrue(any("execution identity differs" in reason for reason in report["reasons"]))

    def test_deb_payload_diff_is_recorded_without_script_execution(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right", payload="changed\n")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        self.assertTrue(any(item["area"] == "data" and item["path"] == "usr/share/fixture" for item in report["package_file_differences"]))

    def test_commit_or_version_mismatch_holds(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right", commit=COMMIT_B)
        self.assertEqual(compare_bundles(left, right, output_dir=self.root / "comparison")["decision"], "HOLD")

    def test_version_package_and_architecture_identity_mismatches_hold(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right", version="2.3.5")
        report = compare_bundles(left, right, output_dir=self.root / "comparison-version")
        self.assertEqual(report["decision"], "HOLD")
        right2 = make_bundle(self.root / "right2")
        manifest_path = right2 / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["package"] = "different-package"
        manifest["architecture"] = "arm64"
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        self.assertEqual(compare_bundles(left, right2, output_dir=self.root / "comparison-identity")["decision"], "HOLD")

    def test_build_changes_identity_field_mismatch_is_hold(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right")
        changes = next((right / "assets").glob("*.changes"))
        changes.write_text(changes.read_text().replace("Distribution: unstable", "Distribution: testing"))
        manifest_path = right / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        record = next(item for item in manifest["assets"] if item["name"] == changes.name)
        record["size"], record["sha256"] = changes.stat().st_size, digest(changes)
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        self.assertIn("package metadata identity mismatch", " ".join(report["reasons"]))

    def test_missing_or_tampered_artifact_and_environment_record_hold(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right")
        (right / "assets" / f"{PACKAGE}_{VERSION}.tar.xz").write_bytes(b"tampered")
        report = compare_bundles(left, right, output_dir=self.root / "comparison")
        self.assertEqual(report["decision"], "HOLD")
        (right / "assets" / f"{PACKAGE}_{VERSION}.tar.xz").unlink()
        self.assertEqual(compare_bundles(left, right, output_dir=self.root / "comparison")["decision"], "HOLD")

    def test_two_build_attestation_contains_both_artifact_ids_and_manifest_hashes(self):
        first = make_bundle(self.root / "first")
        second = make_bundle(self.root / "second")
        report_dir = self.root / "compare"
        compare_bundles(first, second, output_dir=report_dir)
        attestation = create_rc_attestation(first, second, report_dir / "comparison.json", first_artifact_id=101, second_artifact_id=102)
        self.assertEqual(attestation["decision"], "PASS")
        self.assertEqual([entry["artifact_id"] for entry in attestation["builds"]], [101, 102])
        manifest = json.loads((first / "manifest.json").read_text())
        self.assertTrue(manifest["pre_tag_attestation"]["sha256"])
        self.assertTrue((first / "pretag-comparison.json").is_file())

    def test_attestation_rejects_duplicate_build_ids_or_nonpassing_report(self):
        first = make_bundle(self.root / "first")
        second = make_bundle(self.root / "second")
        report_dir = self.root / "compare"
        compare_bundles(first, second, output_dir=report_dir)
        with self.assertRaises(PipelineError):
            create_rc_attestation(first, second, report_dir / "comparison.json", first_artifact_id=1, second_artifact_id=1)
        (report_dir / "comparison.json").write_text('{"decision":"HOLD"}')
        with self.assertRaises(PipelineError):
            create_rc_attestation(first, second, report_dir / "comparison.json", first_artifact_id=1, second_artifact_id=2)

    def test_verified_candidate_cannot_attach_a_hold_report(self):
        bundle = make_bundle(self.root / "bundle")
        comparison = self.root / "comparison.json"
        comparison.write_text('{"decision":"HOLD"}')
        with self.assertRaisesRegex(PipelineError, "HOLD"):
            attach_comparison(bundle, comparison)

    def test_verified_candidate_carries_rc_and_tag_provenance_checksums(self):
        bundle = make_bundle(self.root / "bundle")
        comparison = self.root / "comparison.json"
        comparison.write_text('{"decision":"PASS"}')
        provenance = self.root / "rc-provenance.json"
        provenance.write_text('{"artifact_id":456}')
        metadata = self.root / "tag-metadata.json"
        metadata.write_text('{"run_id":123}')
        identity = write_tag_identity(
            tag=f"v{VERSION}", tag_object="f" * 40, commit=COMMIT, output=self.root / "tag-identity.json"
        )
        attach_comparison(
            bundle, comparison, rc_provenance=provenance, tag_metadata=metadata,
            tag_identity=self.root / "tag-identity.json", expected_tag_object=identity["annotated_tag_object"],
        )
        manifest = json.loads((bundle / "manifest.json").read_text())
        for key in ("post_tag_comparison", "rc_provenance", "tag_metadata", "tag_identity"):
            item = manifest[key]
            self.assertEqual(item["size"], (bundle / item["name"]).stat().st_size)
            self.assertEqual(item["sha256"], digest(bundle / item["name"]))
        self.assertEqual(manifest["annotated_tag_object"], "f" * 40)
        self.assertEqual(manifest["tag_target_commit"], COMMIT)

    def test_verified_candidate_requires_tag_identity_object_and_commit_agreement(self):
        bundle = make_bundle(self.root / "bundle")
        comparison = self.root / "comparison.json"
        comparison.write_text('{"decision":"PASS"}')
        provenance = self.root / "rc-provenance.json"
        provenance.write_text('{"artifact_id":456}')
        metadata = self.root / "tag-metadata.json"
        metadata.write_text('{"run_id":123}')
        identity = write_tag_identity(
            tag=f"v{VERSION}", tag_object="f" * 40, commit=COMMIT, output=self.root / "tag-identity.json"
        )
        with self.assertRaisesRegex(PipelineError, "build job output"):
            attach_comparison(
                bundle, comparison, rc_provenance=provenance, tag_metadata=metadata,
                tag_identity=self.root / "tag-identity.json", expected_tag_object="e" * 40,
            )
        self.assertEqual(identity["tag_commit"], COMMIT)
        write_tag_identity(tag=f"v{VERSION}", tag_object="f" * 40, commit=COMMIT_B, output=self.root / "wrong-commit.json")
        with self.assertRaisesRegex(PipelineError, "target commit"):
            attach_comparison(
                bundle, comparison, rc_provenance=provenance, tag_metadata=metadata,
                tag_identity=self.root / "wrong-commit.json",
            )
        write_tag_identity(tag="v9.9.9", tag_object="f" * 40, commit=COMMIT, output=self.root / "wrong-tag.json")
        with self.assertRaisesRegex(PipelineError, "tag name"):
            attach_comparison(
                bundle, comparison, rc_provenance=provenance, tag_metadata=metadata,
                tag_identity=self.root / "wrong-tag.json",
            )
        with self.assertRaisesRegex(PipelineError, "tag_identity"):
            attach_comparison(bundle, comparison, rc_provenance=provenance, tag_metadata=metadata)

    def test_tag_identity_must_be_a_well_formed_object_sha_and_commit(self):
        with self.assertRaisesRegex(PipelineError, "tag object"):
            write_tag_identity(tag=f"v{VERSION}", tag_object="not-a-sha", commit=COMMIT, output=self.root / "bad.json")
        with self.assertRaisesRegex(PipelineError, "commit"):
            write_tag_identity(tag=f"v{VERSION}", tag_object="f" * 40, commit="HEAD", output=self.root / "bad.json")
        with self.assertRaisesRegex(PipelineError, "tag name"):
            write_tag_identity(tag="1.2.3", tag_object="f" * 40, commit=COMMIT, output=self.root / "bad.json")

    def test_comparison_report_records_the_annotated_tag_identity(self):
        left = make_bundle(self.root / "left")
        right = make_bundle(self.root / "right")
        identity = {"tag": f"v{VERSION}", "annotated_tag_object": "f" * 40, "tag_commit": COMMIT}
        report = compare_bundles(left, right, output_dir=self.root / "comparison", tag_identity=identity)
        self.assertEqual(report["decision"], "PASS")
        self.assertEqual(report["tag_identity"]["annotated_tag_object"], "f" * 40)
        self.assertEqual(report["tag_identity"]["tag_commit"], COMMIT)
        text = (self.root / "comparison/comparison.md").read_text(encoding="utf-8")
        self.assertIn("annotated tag object SHA", text)
        self.assertIn("f" * 40, text)
        broken = compare_bundles(left, right, output_dir=self.root / "comparison-bad", tag_identity={"tag": "v" + VERSION})
        self.assertEqual(broken["decision"], "HOLD")

    def test_final_decision_is_hold_when_a_required_step_fails_even_if_comparison_passed(self):
        comparison = self.root / "comparison"
        comparison.mkdir()
        (comparison / "comparison.json").write_text('{"schema":1,"decision":"PASS","reasons":[]}')
        evidence = self.root / "accepted-manifest.json"
        evidence.write_text("{}\n")
        record = finalize_decision(
            output_dir=comparison,
            comparison_path=comparison / "comparison.json",
            requirements=[("compare", "success"), ("verified_candidate_upload", "failure")],
            evidence=[("accepted_rc_manifest", evidence)],
            final_artifact_id="123",
        )
        self.assertEqual(record["decision"], "HOLD")
        self.assertEqual(record["comparison_decision"], "PASS")
        self.assertTrue(any("verified_candidate_upload" in reason for reason in record["reasons"]))
        # The successful comparison verdict is preserved, not rewritten to HOLD.
        self.assertEqual(json.loads((comparison / "comparison.json").read_text())["decision"], "PASS")
        self.assertTrue((comparison / "final-decision.json").is_file())
        self.assertIn("Final release decision: HOLD", (comparison / "final-decision.md").read_text(encoding="utf-8"))

    def test_final_decision_pass_requires_all_evidence_and_a_final_artifact_id(self):
        comparison = self.root / "comparison-pass"
        comparison.mkdir()
        (comparison / "comparison.json").write_text('{"schema":1,"decision":"PASS","reasons":[]}')
        evidence = self.root / "manifest.json"
        evidence.write_text("{}\n")
        identity = write_tag_identity(
            tag=f"v{VERSION}", tag_object="f" * 40, commit=COMMIT, output=self.root / "tag-identity.json"
        )
        passing = finalize_decision(
            output_dir=comparison,
            comparison_path=comparison / "comparison.json",
            requirements=[("compare", "success"), ("verified_candidate_upload", "success")],
            evidence=[("tag_candidate_manifest", evidence)],
            final_artifact_id="987",
            tag_identity_path=self.root / "tag-identity.json",
            expected_tag_object=identity["annotated_tag_object"],
        )
        self.assertEqual(passing["decision"], "PASS")
        self.assertEqual(passing["tag_identity"]["tag_commit"], COMMIT)
        missing_evidence = finalize_decision(
            output_dir=self.root / "final-missing",
            comparison_path=comparison / "comparison.json",
            requirements=[("compare", "success")],
            evidence=[("tag_candidate_manifest", self.root / "does-not-exist.json")],
            final_artifact_id="987",
        )
        self.assertEqual(missing_evidence["decision"], "HOLD")
        self.assertTrue(any("missing or empty" in reason for reason in missing_evidence["reasons"]))
        no_id = finalize_decision(
            output_dir=self.root / "final-no-id",
            comparison_path=comparison / "comparison.json",
            requirements=[("compare", "success")],
            evidence=[("tag_candidate_manifest", evidence)],
            final_artifact_id="",
        )
        self.assertEqual(no_id["decision"], "HOLD")
        skipped = finalize_decision(
            output_dir=self.root / "final-skipped",
            comparison_path=comparison / "comparison.json",
            requirements=[("final_live_ref", "skipped")],
            evidence=[("tag_candidate_manifest", evidence)],
            final_artifact_id="987",
        )
        self.assertEqual(skipped["decision"], "HOLD")
        self.assertTrue(any("not-run" in item["outcome"] or "skipped" in item["outcome"] for item in skipped["requirements"]))
        wrong_object = finalize_decision(
            output_dir=self.root / "final-wrong-object",
            comparison_path=comparison / "comparison.json",
            requirements=[("compare", "success")],
            evidence=[("tag_candidate_manifest", evidence)],
            final_artifact_id="987",
            tag_identity_path=self.root / "tag-identity.json",
            expected_tag_object="e" * 40,
        )
        self.assertEqual(wrong_object["decision"], "HOLD")
        no_comparison = finalize_decision(
            output_dir=self.root / "final-no-comparison",
            comparison_path=self.root / "absent.json",
            requirements=[("compare", "success")],
            evidence=[("tag_candidate_manifest", evidence)],
            final_artifact_id="987",
        )
        self.assertEqual(no_comparison["decision"], "HOLD")
        self.assertEqual(no_comparison["comparison_decision"], "unavailable")

    def test_rc_requirements_record_dependency_results_and_artifact_ids(self):
        output = self.root / "requirements.json"
        github_output = self.root / "github-output.txt"
        record = record_requirements(
            output=output,
            requirements=[("resolve", "success"), ("build_a", "success"), ("build_b", "success")],
            artifact_ids=[("build_a", "11"), ("build_b", "12")],
            github_output=github_output,
        )
        self.assertTrue(record["ready"])
        self.assertEqual(github_output.read_text(encoding="utf-8"), "ready=1\n")
        self.assertEqual(json.loads(output.read_text())["requirements"][1]["name"], "build_a")
        failed = record_requirements(
            output=self.root / "requirements-fail.json",
            requirements=[("build_a", "failure")],
            artifact_ids=[("build_a", ""), ("build_b", "11")],
            github_output=self.root / "github-output-fail.txt",
        )
        self.assertFalse(failed["ready"])
        self.assertEqual((self.root / "github-output-fail.txt").read_text(encoding="utf-8"), "ready=0\n")
        self.assertTrue(any("did not succeed" in reason for reason in failed["reasons"]))
        self.assertTrue(any("missing" in reason for reason in failed["reasons"]))
        duplicate = record_requirements(
            output=self.root / "requirements-duplicate.json",
            requirements=[("build_a", "success"), ("build_b", "success")],
            artifact_ids=[("build_a", "11"), ("build_b", "11")],
        )
        self.assertFalse(duplicate["ready"])
        self.assertTrue(any("not distinct" in reason for reason in duplicate["reasons"]))

    def test_finalize_cli_exits_zero_only_for_pass_and_always_writes_the_record(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "release_pipeline.py"
        comparison = self.root / "cli-comparison"
        comparison.mkdir()
        (comparison / "comparison.json").write_text('{"schema":1,"decision":"PASS","reasons":[]}')
        evidence = self.root / "cli-evidence.json"
        evidence.write_text("{}\n")
        identity = write_tag_identity(
            tag=f"v{VERSION}", tag_object="f" * 40, commit=COMMIT, output=self.root / "cli-identity.json"
        )
        common = ["--comparison", str(comparison / "comparison.json"), "--evidence", f"manifest={evidence}"]
        passing = subprocess.run(
            [
                sys.executable, str(script), "finalize", "--output", str(self.root / "cli-pass"),
                *common, "--require", "compare=success", "--final-artifact-id", "55",
                "--tag-identity", str(self.root / "cli-identity.json"),
                "--expected-tag-object", identity["annotated_tag_object"],
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(passing.returncode, 0, passing.stderr)
        self.assertEqual(json.loads((self.root / "cli-pass/final-decision.json").read_text())["decision"], "PASS")
        holding = subprocess.run(
            [
                sys.executable, str(script), "finalize", "--output", str(self.root / "cli-hold"),
                *common, "--require", "compare=success",
                "--require", "verified_candidate_upload=failure", "--final-artifact-id", "55",
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(holding.returncode, 1, holding.stderr)
        written = json.loads((self.root / "cli-hold/final-decision.json").read_text())
        self.assertEqual(written["decision"], "HOLD")
        # The comparison verdict and the diagnostic record survive the non-zero exit.
        self.assertEqual(written["comparison_decision"], "PASS")
        self.assertIn("Final release decision: HOLD", (self.root / "cli-hold/final-decision.md").read_text())

    def test_zip_extraction_rejects_path_traversal(self):
        archive_path = self.root / "bad.zip"
        with zipfile.ZipFile(archive_path, "w") as archive:
            archive.writestr("../escape", "bad")
        with self.assertRaisesRegex(PipelineError, "unsafe path"):
            extract_zip_safely(archive_path, self.root / "extract")

    def test_expired_artifact_api_response_stops_before_download(self):
        with patch("release_pipeline._gh_json", return_value={"id": 7, "expired": True}):
            with self.assertRaisesRegex(PipelineError, "expired"):
                _download_artifact("owner/repo", 7, self.root / "bundle")

    def test_rc_run_attempt_repo_and_workflow_provenance_are_required(self):
        metadata = {
            "schema": 1, "version": VERSION, "commit": COMMIT, "run_id": 123,
            "run_attempt": 2, "artifact_id": 456, "manifest_sha256": "c" * 64,
            "deb_sha256": "d" * 64,
        }
        metadata_path = self.root / "tag-metadata.json"
        metadata_path.write_text(json.dumps(metadata))
        run = {"id": 123, "run_attempt": 1, "status": "completed", "conclusion": "success", "event": "workflow_dispatch", "head_sha": COMMIT, "repository": {"full_name": "owner/repo"}, "workflow_id": 44, "path": ".github/workflows/build-rc.yml"}
        with patch("release_pipeline._gh_json", return_value=run):
            with self.assertRaisesRegex(PipelineError, "run/attempt"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")

        run["run_attempt"] = 2
        run["repository"] = {"full_name": "attacker/repo"}
        with patch("release_pipeline._gh_json", return_value=run):
            with self.assertRaisesRegex(PipelineError, "different repository"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")

        run["repository"] = {"full_name": "owner/repo"}
        workflow = {"id": 44, "path": ".github/workflows/not-rc.yml"}
        with patch("release_pipeline._gh_json", side_effect=[run, workflow]):
            with self.assertRaisesRegex(PipelineError, "RC workflow"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")

    def test_rc_artifact_must_be_the_exact_nonexpired_artifact_from_selected_run(self):
        metadata = {
            "schema": 1, "version": VERSION, "commit": COMMIT, "run_id": 123,
            "run_attempt": 1, "artifact_id": 456, "manifest_sha256": "c" * 64,
            "deb_sha256": "d" * 64,
        }
        metadata_path = self.root / "tag-metadata.json"
        metadata_path.write_text(json.dumps(metadata))
        run = {"id": 123, "run_attempt": 1, "status": "completed", "conclusion": "success", "event": "workflow_dispatch", "head_sha": COMMIT, "repository": {"full_name": "owner/repo"}, "workflow_id": 44, "path": ".github/workflows/build-rc.yml"}
        workflow = {"id": 44, "path": ".github/workflows/build-rc.yml"}
        expired = {"id": 456, "expired": True}
        with patch("release_pipeline._gh_json", side_effect=[run, workflow, expired]):
            with self.assertRaisesRegex(PipelineError, "expired"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")

    def test_rc_run_head_sha_must_equal_the_built_commit_in_tag_metadata(self):
        metadata = {
            "schema": 1, "version": VERSION, "commit": COMMIT, "run_id": 123,
            "run_attempt": 1, "artifact_id": 456, "manifest_sha256": "c" * 64,
            "deb_sha256": "d" * 64,
        }
        metadata_path = self.root / "tag-metadata.json"
        metadata_path.write_text(json.dumps(metadata))
        run = {
            "id": 123, "run_attempt": 1, "status": "completed", "conclusion": "success",
            "event": "workflow_dispatch", "head_sha": COMMIT_B,
            "repository": {"full_name": "owner/repo"}, "workflow_id": 44,
            "path": ".github/workflows/build-rc.yml",
        }
        with patch("release_pipeline._gh_json", return_value=run):
            with self.assertRaisesRegex(PipelineError, "head SHA differs"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")
        run["head_sha"] = ""
        with patch("release_pipeline._gh_json", return_value=run):
            with self.assertRaisesRegex(PipelineError, "head SHA is missing"):
                verify_and_fetch_rc(metadata_path, "owner/repo", self.root / "accepted")

    def test_artifact_download_checks_api_size_and_extracts_by_exact_id(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("manifest.json", "{}")
        payload = buffer.getvalue()
        api_record = {"id": 7, "name": "exact-rc", "expired": False, "size_in_bytes": len(payload)}
        completed = subprocess.CompletedProcess(["gh", "api"], 0, stdout=payload, stderr=b"")
        with patch("release_pipeline._gh_json", return_value=api_record), patch("release_pipeline.subprocess.run", return_value=completed) as run:
            record = _download_artifact("owner/repo", 7, self.root / "bundle")
        self.assertEqual((self.root / "bundle/manifest.json").read_text(), "{}")
        self.assertEqual(record["downloaded_archive_size"], len(payload))
        self.assertEqual(record["downloaded_archive_sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(run.call_args.args[0], ["gh", "api", "repos/owner/repo/actions/artifacts/7/zip"])
        mismatched = {**api_record, "size_in_bytes": len(payload) + 1}
        with patch("release_pipeline._gh_json", return_value=mismatched), patch("release_pipeline.subprocess.run", return_value=completed):
            with self.assertRaisesRegex(PipelineError, "archive size differs"):
                _download_artifact("owner/repo", 7, self.root / "other")


if __name__ == "__main__":
    unittest.main()
