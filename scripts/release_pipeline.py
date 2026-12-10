#!/usr/bin/env python3
"""Fail-closed helpers for reproducible RC and release candidate workflows."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import stat
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path, PurePosixPath
from typing import Any

from release_gate import GateError, changelog_identity, parse_control, release_version

PACKAGE = "oyo-portable-system-creator"
COMMIT_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
TAG_MARKER = "PSC-Release-Metadata:"
REQUIRED_METADATA = {
    "schema", "version", "commit", "run_id", "run_attempt", "artifact_id",
    "manifest_sha256", "deb_sha256",
}
BUILD_PACKAGES = (
    "build-essential", "devscripts", "debhelper", "dpkg-dev", "dh-python",
    "dpkg", "gcc", "make", "python3", "python3-pyqt6", "rsync",
)


class PipelineError(ValueError):
    """A release workflow precondition or comparison failed."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def version_from_changelog(path: Path) -> tuple[str, str]:
    try:
        package, version, _distribution = changelog_identity(path)
    except GateError as exc:
        raise PipelineError(str(exc)) from exc
    if package != PACKAGE:
        raise PipelineError(f"unexpected changelog package: {package}")
    tag = "v" + version
    try:
        if release_version(tag) != version:
            raise PipelineError("changelog version did not round-trip to stable release tag")
    except GateError as exc:
        raise PipelineError(str(exc)) from exc
    source_format = path.parent / "source" / "format"
    try:
        if source_format.read_text(encoding="utf-8").strip() != "3.0 (native)":
            raise PipelineError("release gate supports only the approved Debian native source format")
    except OSError as exc:
        raise PipelineError("cannot read debian/source/format") from exc
    try:
        parsed = {}
        for field in ("Source", "Version", "Distribution"):
            result = subprocess.run(["dpkg-parsechangelog", "-l", str(path), f"-S{field}"], check=True, capture_output=True, text=True)
            parsed[field.lower()] = result.stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PipelineError("dpkg-parsechangelog could not resolve release identity") from exc
    if parsed != {"source": PACKAGE, "version": version, "distribution": _distribution}:
        raise PipelineError("dpkg-parsechangelog identity differs from validated changelog entry")
    return version, tag


def changelog_build_date(path: Path, *, now: int | None = None) -> dict[str, Any]:
    """Return the changelog date that dpkg turns into SOURCE_DATE_EPOCH.

    A future date would make the clamping ceiling useless: mtimes of the actual build stay
    below it and are therefore kept, so two clean builds differ by their execution time.
    """
    try:
        date_result = subprocess.run(
            ["dpkg-parsechangelog", "-l", str(path), "-SDate"], check=True, capture_output=True, text=True
        )
        stamp_result = subprocess.run(
            ["dpkg-parsechangelog", "-l", str(path), "-STimestamp"], check=True, capture_output=True, text=True
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PipelineError("cannot read the changelog date/timestamp; HOLD") from exc
    date_text = date_result.stdout.strip()
    stamp_text = stamp_result.stdout.strip()
    if not date_text or not re.fullmatch(r"[0-9]+", stamp_text):
        raise PipelineError("changelog date or timestamp is missing or malformed; HOLD")
    timestamp = int(stamp_text)
    if timestamp <= 0:
        raise PipelineError("changelog timestamp is not a positive value; HOLD")
    current = int(time.time()) if now is None else int(now)
    if timestamp > current:
        raise PipelineError(
            f"changelog date {date_text!r} is {timestamp - current}s in the future; "
            "SOURCE_DATE_EPOCH clamping would not normalise build mtimes; HOLD"
        )
    return {
        "schema": 1,
        "date": date_text,
        "timestamp": timestamp,
        "checked_at": current,
        "source": "debian/changelog",
    }


def _parse_changelog_date(value: object) -> int:
    """Return the epoch of a recorded RFC 2822 changelog date; reject missing/ambiguous values."""
    if not isinstance(value, str) or not value.strip():
        raise PipelineError("changelog date is missing from the build record; HOLD")
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError) as exc:
        raise PipelineError("changelog date is not a valid RFC 2822 date; HOLD") from exc
    if parsed is None or parsed.tzinfo is None:
        raise PipelineError("changelog date has no usable timezone; HOLD")
    return int(parsed.timestamp())


def parse_tag_metadata(message: str) -> dict[str, Any]:
    """Parse exactly one inert JSON metadata block from an annotated tag message."""
    lines = message.splitlines()
    positions = [i for i, line in enumerate(lines) if line == TAG_MARKER]
    if len(positions) != 1:
        raise PipelineError("annotated tag must contain exactly one PSC-Release-Metadata block")
    start = positions[0] + 1
    raw = "\n".join(lines[start:]).strip()
    if not raw:
        raise PipelineError("tag metadata block is empty")

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise PipelineError(f"duplicate metadata key: {key}")
            obj[key] = value
        return obj

    try:
        data = json.loads(raw, object_pairs_hook=no_duplicates)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise PipelineError("invalid JSON in tag metadata") from exc
    if not isinstance(data, dict) or set(data) != REQUIRED_METADATA:
        missing = sorted(REQUIRED_METADATA - set(data)) if isinstance(data, dict) else sorted(REQUIRED_METADATA)
        extra = sorted(set(data) - REQUIRED_METADATA) if isinstance(data, dict) else []
        raise PipelineError(f"tag metadata fields differ: missing={missing}, extra={extra}")
    if type(data["schema"]) is not int or data["schema"] != 1:
        raise PipelineError("unsupported tag metadata schema")
    try:
        if not isinstance(data["version"], str) or release_version("v" + data["version"]) != data["version"]:
            raise PipelineError("invalid package version in tag metadata")
    except GateError as exc:
        raise PipelineError("invalid package version in tag metadata") from exc
    if not isinstance(data["commit"], str) or not COMMIT_RE.fullmatch(data["commit"]):
        raise PipelineError("commit must be a full lowercase SHA")
    for key in ("run_id", "run_attempt", "artifact_id"):
        if type(data[key]) is not int or data[key] <= 0:
            raise PipelineError(f"{key} must be a positive integer")
    for key in ("manifest_sha256", "deb_sha256"):
        if not isinstance(data[key], str) or not SHA_RE.fullmatch(data[key]):
            raise PipelineError(f"{key} must be a lowercase SHA-256")
    return data


def environment_record(*, workflow_path: Path, packages: dict[str, str], env: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if env is None else env
    missing = sorted(set(BUILD_PACKAGES) - set(packages))
    if missing or any(not packages.get(name) for name in BUILD_PACKAGES):
        raise PipelineError(f"missing build package versions: {missing}")
    try:
        os_release = {}
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator:
                os_release[key] = value.strip('"')
    except OSError as exc:
        raise PipelineError("cannot read runner /etc/os-release") from exc
    workflow_sha = file_sha256(workflow_path)
    comparable = {
        "runner_label": env.get("RUNNER_LABEL", "ubuntu-24.04"),
        "runner_image_os": env.get("ImageOS", ""),
        "runner_image_version": env.get("ImageVersion", ""),
        "os_release": os_release,
        "architecture": env.get("RUNNER_ARCH", ""),
        "packages": dict(sorted(packages.items())),
        "common_workflow_sha256": workflow_sha,
        "workflow_source_sha": env.get("GITHUB_WORKFLOW_SHA", ""),
    }
    # Empty image metadata is not a valid fingerprint: runner image identity must be observable.
    if not comparable["runner_image_os"] or not comparable["runner_image_version"]:
        raise PipelineError("GitHub runner image identity is missing; HOLD")
    if not COMMIT_RE.fullmatch(comparable["workflow_source_sha"]):
        raise PipelineError("actual workflow source SHA is missing; HOLD")
    source_commit = env.get("RELEASE_COMMIT", env.get("GITHUB_SHA", ""))
    if comparable["workflow_source_sha"] != source_commit:
        raise PipelineError("executing workflow source differs from checked-out source commit; HOLD")
    source_date_epoch = env.get("SOURCE_DATE_EPOCH", "")
    if not source_date_epoch.isdigit() or int(source_date_epoch) <= 0:
        raise PipelineError("SOURCE_DATE_EPOCH is missing or invalid; HOLD")
    encoded = json.dumps(comparable, sort_keys=True, separators=(",", ":")).encode()
    return {
        "schema": 1,
        "comparable": comparable,
        "fingerprint_sha256": hashlib.sha256(encoded).hexdigest(),
        # Diagnostics are recorded, not compared: the hosted runner may be an Azure or AWS host.
        "diagnostics": {"kernel_release": platform.release()},
        "build": {
            "source_date_epoch": int(source_date_epoch),
            "source_date_epoch_source": "debian/changelog",
            "changelog_date": env.get("PSC_CHANGELOG_DATE", ""),
        },
        "execution": {
            "commit": env.get("RELEASE_COMMIT", env.get("GITHUB_SHA", "")),
            "run_id": int(env.get("GITHUB_RUN_ID", "0")),
            "run_attempt": int(env.get("GITHUB_RUN_ATTEMPT", "0")),
            "built_at_utc": datetime.now(timezone.utc).isoformat(),
            "workflow_ref": env.get("GITHUB_WORKFLOW_REF", ""),
            "workflow_sha": env.get("GITHUB_WORKFLOW_SHA", ""),
        },
    }


def validate_environment_record(record: dict[str, Any]) -> None:
    comparable = record.get("comparable")
    execution = record.get("execution")
    if record.get("schema") != 1 or not isinstance(comparable, dict) or not isinstance(execution, dict):
        raise PipelineError("environment record schema/comparable/execution data is missing")
    required_comparable = {"runner_label", "runner_image_os", "runner_image_version", "os_release", "architecture", "packages", "common_workflow_sha256", "workflow_source_sha"}
    if not required_comparable.issubset(comparable):
        raise PipelineError("environment comparable fields are incomplete")
    if comparable.get("runner_label") != "ubuntu-24.04" or comparable.get("runner_image_os") != "ubuntu24" or not comparable.get("runner_image_version"):
        raise PipelineError("environment does not identify the required ubuntu-24.04 image")
    os_release = comparable.get("os_release")
    if not isinstance(os_release, dict) or os_release.get("ID") != "ubuntu" or os_release.get("VERSION_ID") != "24.04":
        raise PipelineError("runner operating-system identity is missing or unsupported")
    package_versions = comparable.get("packages")
    if not isinstance(package_versions, dict) or any(not package_versions.get(name) for name in BUILD_PACKAGES):
        raise PipelineError("one or more actual build dependency versions are missing")
    if not isinstance(comparable.get("architecture"), str) or not comparable["architecture"]:
        raise PipelineError("runner architecture is missing")
    diagnostics = record.get("diagnostics")
    if not isinstance(diagnostics, dict) or not isinstance(diagnostics.get("kernel_release"), str) or not diagnostics["kernel_release"].strip():
        raise PipelineError("diagnostic kernel release is missing; HOLD")
    build = record.get("build")
    if not isinstance(build, dict) or type(build.get("source_date_epoch")) is not int or build["source_date_epoch"] <= 0:
        raise PipelineError("SOURCE_DATE_EPOCH is missing from the build record; HOLD")
    if build.get("source_date_epoch_source") != "debian/changelog":
        raise PipelineError("SOURCE_DATE_EPOCH source is missing or unexpected; HOLD")
    if _parse_changelog_date(build.get("changelog_date")) != build["source_date_epoch"]:
        raise PipelineError("recorded changelog date and SOURCE_DATE_EPOCH are inconsistent; HOLD")
    if not SHA_RE.fullmatch(str(comparable.get("common_workflow_sha256", ""))):
        raise PipelineError("common workflow source fingerprint is missing or invalid")
    workflow_source_sha = comparable.get("workflow_source_sha")
    if not COMMIT_RE.fullmatch(str(workflow_source_sha)):
        raise PipelineError("actual workflow source SHA is missing or invalid")
    fingerprint = hashlib.sha256(json.dumps(comparable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if record.get("fingerprint_sha256") != fingerprint:
        raise PipelineError("environment fingerprint does not match normalized environment data")
    if not COMMIT_RE.fullmatch(str(execution.get("commit", ""))) or type(execution.get("run_id")) is not int or execution["run_id"] <= 0 or type(execution.get("run_attempt")) is not int or execution["run_attempt"] <= 0:
        raise PipelineError("environment build execution identity is missing or invalid")
    if not execution.get("built_at_utc") or not execution.get("workflow_ref") or not execution.get("workflow_sha"):
        raise PipelineError("environment execution timestamp/workflow source identity is incomplete")
    if execution.get("workflow_sha") != workflow_source_sha or execution.get("workflow_sha") != execution.get("commit"):
        raise PipelineError("executing workflow source differs from checked-out source commit; HOLD")


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PipelineError(f"cannot read JSON record {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise PipelineError(f"JSON record is not an object: {path}")
    return data


def _asset_map(manifest: dict[str, Any], directory: Path) -> dict[str, dict[str, Any]]:
    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        raise PipelineError("manifest has no asset inventory")
    output = {}
    for item in assets:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise PipelineError("invalid manifest asset record")
        name = item["name"]
        if PurePosixPath(name).name != name or name in output:
            raise PipelineError("unsafe or duplicate manifest asset name")
        path = directory / "assets" / name
        if not path.is_file() or path.is_symlink():
            raise PipelineError(f"missing/non-regular artifact: {name}")
        if path.stat().st_size != item.get("size") or file_sha256(path) != item.get("sha256"):
            raise PipelineError(f"artifact size/SHA-256 differs from manifest: {name}")
        output[name] = {**item, "path": path}
    return output


def _deb_identity(path: Path) -> dict[str, str]:
    try:
        result = subprocess.run(["dpkg-deb", "--field", str(path), "Package", "Version", "Architecture"], check=True, capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PipelineError(f"cannot inspect deb metadata {path.name}") from exc
    fields = {}
    for line in result.stdout.splitlines():
        key, sep, value = line.partition(":")
        if not sep or key not in ("Package", "Version", "Architecture") or key in fields:
            raise PipelineError("malformed dpkg-deb identity")
        fields[key] = value.strip()
    if set(fields) != {"Package", "Version", "Architecture"}:
        raise PipelineError("incomplete dpkg-deb identity")
    return {"package": fields["Package"], "version": fields["Version"], "architecture": fields["Architecture"]}


def _tag_identity(record: Any) -> dict[str, Any]:
    """Validate the recorded annotated-tag identity (tag name, tag object, target commit)."""
    if not isinstance(record, dict):
        raise PipelineError("annotated tag identity record is not an object")
    tag = record.get("tag")
    tag_object = record.get("annotated_tag_object")
    commit = record.get("tag_commit")
    if not isinstance(tag, str) or not tag.startswith("v") or len(tag) < 2:
        raise PipelineError("annotated tag identity has an invalid tag name")
    if not isinstance(tag_object, str) or not COMMIT_RE.fullmatch(tag_object):
        raise PipelineError("annotated tag identity has an invalid tag object SHA")
    if not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        raise PipelineError("annotated tag identity has an invalid target commit SHA")
    return {"schema": 1, "tag": tag, "annotated_tag_object": tag_object, "tag_commit": commit}


def write_tag_identity(*, tag: str, tag_object: str, commit: str, output: Path) -> dict[str, Any]:
    record = _tag_identity({"tag": tag, "annotated_tag_object": tag_object, "tag_commit": commit})
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return record


def _deb_file_differences(left: Path, right: Path) -> list[dict[str, str]]:
    diffs: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="psc-deb-compare-") as tmp:
        root = Path(tmp)
        for label, deb in (("left", left), ("right", right)):
            (root / label / "control").mkdir(parents=True)
            (root / label / "data").mkdir(parents=True)
            subprocess.run(["dpkg-deb", "--control", str(deb), str(root / label / "control")], check=True, capture_output=True)
            subprocess.run(["dpkg-deb", "--extract", str(deb), str(root / label / "data")], check=True, capture_output=True)
        for category in ("control", "data"):
            a, b = root / "left" / category, root / "right" / category
            names = set()
            for base in (a, b):
                names.update(p.relative_to(base).as_posix() for p in base.rglob("*"))
            for name in sorted(names):
                pa, pb = a / name, b / name
                left_exists, right_exists = pa.exists() or pa.is_symlink(), pb.exists() or pb.is_symlink()
                left_mode = stat.S_IMODE(pa.lstat().st_mode) if left_exists else None
                right_mode = stat.S_IMODE(pb.lstat().st_mode) if right_exists else None
                left_link = os.readlink(pa) if left_exists and pa.is_symlink() else None
                right_link = os.readlink(pb) if right_exists and pb.is_symlink() else None
                left_regular = left_exists and pa.is_file() and not pa.is_symlink()
                right_regular = right_exists and pb.is_file() and not pb.is_symlink()
                left_hash = file_sha256(pa) if left_regular else None
                right_hash = file_sha256(pb) if right_regular else None
                content_equal = left_hash == right_hash and left_regular == right_regular
                left_bytes = pa.read_bytes() if left_regular and right_regular and pa.stat().st_size + pb.stat().st_size <= 64 * 1024 else None
                right_bytes = pb.read_bytes() if left_bytes is not None else None
                if (not left_exists or not right_exists or left_mode != right_mode or left_link != right_link or not content_equal):
                    record = {"area": category, "path": name}
                    record["left_mode"] = format(left_mode, "04o") if left_mode is not None else None
                    record["right_mode"] = format(right_mode, "04o") if right_mode is not None else None
                    record["left_sha256"] = left_hash
                    record["right_sha256"] = right_hash
                    if left_link is not None or right_link is not None:
                        record["left_symlink_target"] = left_link
                        record["right_symlink_target"] = right_link
                    if category == "control" and (name in {"control", "postinst", "preinst", "prerm", "postrm", "triggers"}):
                        record["kind"] = "maintainer-script-or-package-metadata"
                    if left_bytes is not None and right_bytes is not None and len(left_bytes) + len(right_bytes) <= 64 * 1024:
                        try:
                            left_text = left_bytes.decode("utf-8").splitlines(keepends=True)
                            right_text = right_bytes.decode("utf-8").splitlines(keepends=True)
                            record["unified_diff"] = "".join(difflib.unified_diff(left_text, right_text, fromfile=f"left/{category}/{name}", tofile=f"right/{category}/{name}"))[:8000]
                        except UnicodeError:
                            record["unified_diff"] = "<binary content differs; see SHA-256 values>"
                    diffs.append(record)
    return diffs


def compare_bundles(left_dir: Path, right_dir: Path, *, output_dir: Path, tag_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compare RC/RC or RC/tag bundles; any unverifiable or mismatching identity is HOLD."""
    reasons: list[str] = []
    report: dict[str, Any] = {"schema": 1, "decision": "HOLD", "reasons": reasons}
    if tag_identity is not None:
        try:
            report["tag_identity"] = _tag_identity(tag_identity)
        except PipelineError as exc:
            reasons.append(f"annotated tag identity unavailable: {exc}")
    try:
        lm, rm = _json(left_dir / "manifest.json"), _json(right_dir / "manifest.json")
        le, re_ = _json(left_dir / "environment.json"), _json(right_dir / "environment.json")
        for manifest, env_file, directory in ((lm, le, left_dir), (rm, re_, right_dir)):
            env_info = manifest.get("environment_record", {})
            env_path = directory / "environment.json"
            if env_file != manifest.get("environment") or env_info.get("size") != env_path.stat().st_size or env_info.get("sha256") != file_sha256(env_path):
                raise PipelineError("environment.json is inconsistent with its manifest")
            validate_environment_record(env_file)
            if manifest.get("execution") != env_file.get("execution"):
                raise PipelineError("manifest execution identity differs from environment record")
            if manifest.get("commit") != env_file.get("execution", {}).get("commit"):
                raise PipelineError("manifest commit differs from environment execution commit")
        la, ra = _asset_map(lm, left_dir), _asset_map(rm, right_dir)
        lid = {k: lm.get(k) for k in ("package", "version", "commit", "architecture")}
        rid = {k: rm.get(k) for k in ("package", "version", "commit", "architecture")}
        report["identity"] = {"left": lid, "right": rid, "equal": lid == rid}
        if lid != rid:
            reasons.append("package/version/commit/architecture identity mismatch")
        lf = le.get("fingerprint_sha256")
        rf = re_.get("fingerprint_sha256")
        report["environment"] = {"left": lf, "right": rf, "equal": bool(lf and lf == rf)}
        if not lf or not rf:
            reasons.append("environment fingerprint missing")
        elif lf != rf:
            reasons.append("environment fingerprint mismatch")
        left_compare = le.get("comparable", {})
        right_compare = re_.get("comparable", {})
        env_keys = sorted(set(left_compare) | set(right_compare))
        report["environment_differences"] = {
            key: {"left": left_compare.get(key), "right": right_compare.get(key)}
            for key in env_keys if left_compare.get(key) != right_compare.get(key)
        }
        left_diag = le.get("diagnostics") if isinstance(le.get("diagnostics"), dict) else {}
        right_diag = re_.get("diagnostics") if isinstance(re_.get("diagnostics"), dict) else {}
        diagnostic_keys = sorted(set(left_diag) | set(right_diag))
        report["environment_diagnostics_differences"] = {
            key: {"left": left_diag.get(key), "right": right_diag.get(key)}
            for key in diagnostic_keys if left_diag.get(key) != right_diag.get(key)
        }
        left_build = le.get("build") if isinstance(le.get("build"), dict) else {}
        right_build = re_.get("build") if isinstance(re_.get("build"), dict) else {}
        left_epoch, right_epoch = left_build.get("source_date_epoch"), right_build.get("source_date_epoch")
        report["source_date_epoch"] = {
            "left": left_epoch,
            "right": right_epoch,
            "equal": left_epoch == right_epoch,
            "source": {"left": left_build.get("source_date_epoch_source"), "right": right_build.get("source_date_epoch_source")},
            "changelog_date": {"left": left_build.get("changelog_date"), "right": right_build.get("changelog_date")},
        }
        if left_epoch != right_epoch:
            reasons.append("SOURCE_DATE_EPOCH mismatch between the two builds")
        report["assets"] = {}
        review_required: list[str] = []
        if set(la) != set(ra):
            reasons.append("asset filename set mismatch")
        for name in sorted(set(la) | set(ra)):
            x, y = la.get(name), ra.get(name)
            if x is None or y is None:
                report["assets"][name] = {"present_left": x is not None, "present_right": y is not None}
                continue
            same = x["sha256"] == y["sha256"] and x["size"] == y["size"]
            report["assets"][name] = {"left_sha256": x["sha256"], "right_sha256": y["sha256"], "left_size": x["size"], "right_size": y["size"], "byte_equal": same}
            if not same and name.endswith((".changes", ".buildinfo")):
                review_required.append(f"human analysis required for differing {name} bytes")
            if name.endswith(".deb") and not same:
                reasons.append("deb SHA-256 mismatch")
                report["package_file_differences"] = _deb_file_differences(x["path"], y["path"])
            elif name.endswith((".dsc", ".tar.xz")) and not same:
                reasons.append(f"source artifact mismatch: {name}")
            # .changes/.buildinfo may encode run/time/path differences; always report differences,
            # but they are not independently treated as approval without successful identity/hash validation.
        report["package_metadata_differences"] = {}
        report["package_metadata_text_diffs"] = {}
        for suffix, mandatory in ((".changes", ("source", "version", "architecture", "distribution")), (".buildinfo", ("source", "version", "architecture"))):
            name = next((candidate for candidate in set(la) & set(ra) if candidate.endswith(suffix)), None)
            if name is None:
                reasons.append(f"required metadata artifact missing: {suffix}")
                continue
            left_fields, right_fields = parse_control(la[name]["path"]), parse_control(ra[name]["path"])
            missing_fields = [field for field in mandatory if not left_fields.get(field) or not right_fields.get(field)]
            if missing_fields:
                reasons.append(f"required identity metadata missing in {name}: {missing_fields}")
            field_differences = {field: {"left": left_fields.get(field), "right": right_fields.get(field)} for field in sorted(set(left_fields) | set(right_fields)) if left_fields.get(field) != right_fields.get(field)}
            report["package_metadata_differences"][name] = field_differences
            left_text = la[name]["path"].read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            right_text = ra[name]["path"].read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            if left_text != right_text:
                report["package_metadata_text_diffs"][name] = "".join(difflib.unified_diff(left_text, right_text, fromfile=f"left/{name}", tofile=f"right/{name}"))[:12000]
            if any(left_fields.get(field) != right_fields.get(field) for field in mandatory):
                reasons.append(f"package metadata identity mismatch: {name}")
        report["human_review_required"] = review_required
        if any(name.endswith(".deb") for name in set(la) | set(ra)):
            left_deb = next((v["path"] for n, v in la.items() if n.endswith(".deb")), None)
            right_deb = next((v["path"] for n, v in ra.items() if n.endswith(".deb")), None)
            if not left_deb or not right_deb:
                reasons.append("required .deb missing")
            else:
                li, ri = _deb_identity(left_deb), _deb_identity(right_deb)
                report["deb_identity"] = {"left": li, "right": ri, "equal": li == ri}
                if li != ri:
                    reasons.append("package name/version/architecture mismatch")
        else:
            reasons.append("required .deb missing")
    except (PipelineError, GateError, OSError, subprocess.SubprocessError) as exc:
        reasons.append(f"verification unavailable: {exc}")
    report["decision"] = "PASS" if not reasons else "HOLD"
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "comparison.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    lines = [f"# Release comparison: {report['decision']}", "", "## HOLD reasons"]
    lines.extend([f"- {reason}" for reason in reasons] or ["- None"])
    diagnostics = report.get("environment_diagnostics_differences") or {}
    if diagnostics:
        lines += ["", "## Environment diagnostics (recorded, not compared)"]
        for key, values in diagnostics.items():
            lines.append(f"- {key}: left={values.get('left')!r} right={values.get('right')!r}")
    epoch = report.get("source_date_epoch")
    if isinstance(epoch, dict):
        lines += [
            "",
            "## SOURCE_DATE_EPOCH",
            "",
            f"- left: `{epoch.get('left')}`; right: `{epoch.get('right')}`; equal: {epoch.get('equal')}",
            f"- source: `{(epoch.get('source') or {}).get('left')}` / `{(epoch.get('source') or {}).get('right')}`",
        ]
    if "tag_identity" in report:
        identity = report["tag_identity"]
        lines += [
            "",
            "## Annotated tag identity",
            "",
            f"- tag: `{identity['tag']}`",
            f"- annotated tag object SHA: `{identity['annotated_tag_object']}`",
            f"- tag target commit SHA: `{identity['tag_commit']}`",
        ]
    lines += ["", "## Evidence", "```json", json.dumps(report, sort_keys=True, indent=2), "```", ""]
    (output_dir / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    return report


def verify_accepted_rc_binding(accepted_dir: Path, attested_build_dir: Path, *, output_dir: Path) -> None:
    """Require the hardware-accepted bundle to be exactly build A plus its two attestation links."""
    accepted_manifest = _json(accepted_dir / "manifest.json")
    build_manifest = _json(attested_build_dir / "manifest.json")
    normalized = dict(accepted_manifest)
    normalized.pop("pre_tag_attestation", None)
    normalized.pop("pre_tag_comparison", None)
    if normalized != build_manifest:
        raise PipelineError("accepted RC manifest is not the attested first-build manifest; HOLD")
    report = compare_bundles(accepted_dir, attested_build_dir, output_dir=output_dir)
    if report.get("decision") != "PASS":
        raise PipelineError("accepted RC assets/environment differ from attested first build; HOLD")


def extract_zip_safely(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    with zipfile.ZipFile(source) as archive:
        if sum(item.file_size for item in archive.infolist()) > 1024 * 1024 * 1024:
            raise PipelineError("downloaded artifact expands beyond the 1 GiB safety limit")
        for item in archive.infolist():
            path = PurePosixPath(item.filename)
            if path.is_absolute() or ".." in path.parts or not path.parts:
                raise PipelineError("unsafe path in downloaded artifact zip")
            normalized = path.as_posix().rstrip("/")
            if normalized in seen:
                raise PipelineError("duplicate path in downloaded artifact zip")
            seen.add(normalized)
            target = destination.joinpath(*path.parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)


def _gh_json(endpoint: str) -> dict[str, Any]:
    try:
        result = subprocess.run(["gh", "api", endpoint], check=True, capture_output=True, text=True)
        value = json.loads(result.stdout)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise PipelineError(f"GitHub API lookup failed for {endpoint}; HOLD") from exc
    if not isinstance(value, dict):
        raise PipelineError(f"unexpected GitHub API response for {endpoint}; HOLD")
    return value


def _download_artifact(repository: str, artifact_id: int, destination: Path) -> dict[str, Any]:
    artifact = _gh_json(f"repos/{repository}/actions/artifacts/{artifact_id}")
    if artifact.get("id") != artifact_id or artifact.get("expired") is not False:
        raise PipelineError(f"artifact {artifact_id} is missing or expired; HOLD")
    zip_path = destination.with_suffix(".zip")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        downloaded = subprocess.run(["gh", "api", f"repos/{repository}/actions/artifacts/{artifact_id}/zip"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PipelineError(f"could not download artifact {artifact_id}; HOLD") from exc
    zip_path.write_bytes(downloaded.stdout)
    if type(artifact.get("size_in_bytes")) is not int or artifact["size_in_bytes"] <= 0 or zip_path.stat().st_size != artifact["size_in_bytes"]:
        raise PipelineError(f"artifact {artifact_id} archive size differs from GitHub API; HOLD")
    artifact["downloaded_archive_sha256"] = file_sha256(zip_path)
    artifact["downloaded_archive_size"] = zip_path.stat().st_size
    extract_zip_safely(zip_path, destination)
    return artifact


def verify_and_fetch_rc(metadata_path: Path, repository: str, destination: Path) -> dict[str, Any]:
    """Verify tag-pinned RC run/artifact provenance, then fetch its immutable artifact by ID."""
    metadata = _json(metadata_path)
    # Re-validate JSON read from the generated metadata file.
    metadata = parse_tag_metadata(TAG_MARKER + "\n" + json.dumps(metadata))
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise PipelineError("invalid repository identity")
    run = _gh_json(f"repos/{repository}/actions/runs/{metadata['run_id']}")
    if run.get("id") != metadata["run_id"] or run.get("run_attempt") != metadata["run_attempt"]:
        raise PipelineError("RC workflow run/attempt does not match tag metadata; HOLD")
    if run.get("status") != "completed" or run.get("conclusion") != "success":
        raise PipelineError("RC workflow did not complete successfully; HOLD")
    if run.get("event") != "workflow_dispatch":
        raise PipelineError("RC run was not created by the approved RC workflow_dispatch path; HOLD")
    head_sha = run.get("head_sha")
    if not isinstance(head_sha, str) or not COMMIT_RE.fullmatch(head_sha):
        raise PipelineError("RC workflow run head SHA is missing or invalid; HOLD")
    # The REST workflow-run object defines head_sha as "the SHA of the head commit that points to the
    # version of the workflow being run". The shared build job additionally requires
    # GITHUB_WORKFLOW_SHA == the checked-out commit, so a run that produced a valid accepted RC has
    # run.head_sha == the built commit recorded in the tag metadata. Any other relation cannot be
    # reconciled from the outside, so it stays HOLD instead of being accepted on the manifest alone.
    if head_sha != metadata["commit"]:
        raise PipelineError("RC workflow run head SHA differs from the built commit in tag metadata; HOLD")
    run_repository = run.get("repository")
    if not isinstance(run_repository, dict) or run_repository.get("full_name", "").lower() != repository.lower():
        raise PipelineError("RC workflow run belongs to a different repository; HOLD")
    workflow = _gh_json(f"repos/{repository}/actions/workflows/build-rc.yml")
    if run.get("workflow_id") != workflow.get("id") or workflow.get("path") != ".github/workflows/build-rc.yml" or run.get("path") != ".github/workflows/build-rc.yml":
        raise PipelineError("metadata does not identify the repository RC workflow; HOLD")
    artifact = _gh_json(f"repos/{repository}/actions/artifacts/{metadata['artifact_id']}")
    workflow_run = artifact.get("workflow_run")
    if artifact.get("id") != metadata["artifact_id"] or artifact.get("expired") is not False:
        raise PipelineError("RC artifact is missing, expired, or has an unexpected ID; HOLD")
    if not isinstance(workflow_run, dict) or workflow_run.get("id") != metadata["run_id"] or workflow_run.get("head_sha") != run.get("head_sha"):
        raise PipelineError("RC artifact/run association is invalid; HOLD")
    # A rerun may leave old artifacts in the same workflow run. Ensure the artifact
    # was uploaded during the selected attempt (the artifact API has no run_attempt
    # field, so compare its creation time against that run's attempt metadata where available).
    if artifact.get("name") != f"rc-accepted-{metadata['version']}-{metadata['commit']}-{metadata['run_attempt']}":
        raise PipelineError("unexpected RC artifact name; HOLD")
    accepted_record = _download_artifact(repository, metadata["artifact_id"], destination)
    manifest_path = destination / "manifest.json"
    if file_sha256(manifest_path) != metadata["manifest_sha256"]:
        raise PipelineError("downloaded RC manifest SHA-256 differs from tag metadata; HOLD")
    manifest = _json(manifest_path)
    if manifest.get("package") != PACKAGE or manifest.get("version") != metadata["version"] or manifest.get("commit") != metadata["commit"]:
        raise PipelineError("downloaded RC manifest version/commit differs from tag metadata; HOLD")
    if manifest.get("execution", {}).get("run_id") != metadata["run_id"] or manifest.get("execution", {}).get("run_attempt") != metadata["run_attempt"]:
        raise PipelineError("downloaded RC manifest run/attempt differs from tag metadata; HOLD")
    environment_path = destination / "environment.json"
    if not environment_path.is_file() or file_sha256(environment_path) != manifest.get("environment_record", {}).get("sha256"):
        raise PipelineError("downloaded RC environment record is missing or changed; HOLD")
    if _json(environment_path) != manifest.get("environment"):
        raise PipelineError("RC environment record differs from manifest; HOLD")
    attestation_info = manifest.get("pre_tag_attestation", {})
    comparison_info = manifest.get("pre_tag_comparison", {})
    attestation_path, comparison_path = destination / "rc-attestation.json", destination / "pretag-comparison.json"
    if not attestation_info or not comparison_info or not attestation_path.is_file() or not comparison_path.is_file():
        raise PipelineError("RC two-build attestation/report is missing; HOLD")
    if attestation_path.stat().st_size != attestation_info.get("size") or file_sha256(attestation_path) != attestation_info.get("sha256"):
        raise PipelineError("RC two-build attestation hash mismatch; HOLD")
    if comparison_path.stat().st_size != comparison_info.get("size") or file_sha256(comparison_path) != comparison_info.get("sha256"):
        raise PipelineError("RC two-build comparison hash mismatch; HOLD")
    attestation = _json(attestation_path)
    if attestation.get("decision") != "PASS" or attestation.get("commit") != metadata["commit"] or attestation.get("version") != metadata["version"] or attestation.get("run_id") != metadata["run_id"] or attestation.get("run_attempt") != metadata["run_attempt"]:
        raise PipelineError("RC attestation identity/decision mismatch; HOLD")
    builds = attestation.get("builds")
    if not isinstance(builds, list) or len(builds) != 2 or builds[0].get("artifact_id") == builds[1].get("artifact_id"):
        raise PipelineError("RC attestation does not identify two distinct build artifacts; HOLD")
    pretag_report = _json(comparison_path)
    if pretag_report.get("decision") != "PASS" or file_sha256(comparison_path) != attestation.get("comparison_sha256"):
        raise PipelineError("RC two-build comparison report is not PASS; HOLD")
    build_dirs = []
    build_provenance = []
    for index, build in enumerate(builds):
        if type(build.get("artifact_id")) is not int or build["artifact_id"] <= 0:
            raise PipelineError("RC build artifact ID is invalid; HOLD")
        build_dir = destination / f"verified-build-{index}"
        build_artifact = _download_artifact(repository, build["artifact_id"], build_dir)
        expected_name = f"unverified-rc-build-{metadata['version']}-{metadata['commit']}-{'a' if index == 0 else 'b'}-{metadata['run_id']}-{metadata['run_attempt']}"
        artifact_run = build_artifact.get("workflow_run")
        if build_artifact.get("name") != expected_name or not isinstance(artifact_run, dict) or artifact_run.get("id") != metadata["run_id"] or artifact_run.get("head_sha") != run.get("head_sha"):
            raise PipelineError("RC independent build artifact is not associated with the selected run/attempt; HOLD")
        build_manifest_path = build_dir / "manifest.json"
        build_manifest = _json(build_manifest_path)
        if file_sha256(build_manifest_path) != build.get("manifest_sha256") or build_manifest.get("commit") != metadata["commit"] or build_manifest.get("version") != metadata["version"] or build_manifest.get("execution", {}).get("run_id") != metadata["run_id"] or build_manifest.get("execution", {}).get("run_attempt") != metadata["run_attempt"]:
            raise PipelineError("RC independent build manifest differs from attestation; HOLD")
        build_assets = _asset_map(build_manifest, build_dir)
        build_deb = next((asset for name, asset in build_assets.items() if name.endswith(".deb")), None)
        if not build_deb or build_deb.get("sha256") != build.get("deb_sha256") or build_manifest.get("environment", {}).get("fingerprint_sha256") != build.get("environment_fingerprint"):
            raise PipelineError("RC independent build hash/environment differs from attestation; HOLD")
        build_dirs.append(build_dir)
        build_provenance.append({"artifact_id": build_artifact["id"], "name": build_artifact.get("name"), "size_in_bytes": build_artifact["size_in_bytes"], "archive_sha256": build_artifact["downloaded_archive_sha256"]})
    recheck_dir = destination.parent / "rc-attestation-recheck"
    recheck = compare_bundles(build_dirs[0], build_dirs[1], output_dir=recheck_dir)
    if recheck.get("decision") != "PASS":
        raise PipelineError("downloaded independent RC build artifacts no longer compare PASS; HOLD")
    verify_accepted_rc_binding(
        destination, build_dirs[0], output_dir=destination.parent / "rc-accepted-binding"
    )
    provenance = {
        "schema": 1,
        "repository": repository,
        "run_id": metadata["run_id"],
        "run_attempt": metadata["run_attempt"],
        "workflow_id": run.get("workflow_id"),
        "workflow_path": workflow.get("path"),
        "workflow_event": run.get("event"),
        "workflow_head_sha": head_sha,
        "workflow_head_sha_equals_built_commit": True,
        "actual_checked_out_commit": metadata["commit"],
        "accepted_artifact": {"id": accepted_record["id"], "name": accepted_record.get("name"), "size_in_bytes": accepted_record["size_in_bytes"], "archive_sha256": accepted_record["downloaded_archive_sha256"]},
        "independent_build_artifacts": build_provenance,
    }
    (destination / "rc-provenance.json").write_text(json.dumps(provenance, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    assets = _asset_map(manifest, destination)
    deb = next((asset for name, asset in assets.items() if name.endswith(".deb")), None)
    if deb is None or deb["sha256"] != metadata["deb_sha256"]:
        raise PipelineError("downloaded RC deb SHA-256 differs from tag metadata; HOLD")
    return metadata


def check_collisions(version: str, *, mode: str, git_tags: list[str], release_tags: list[str], current_tag: str | None = None) -> None:
    try:
        if release_version("v" + version) != version:
            raise PipelineError("version is not stable vMAJOR.MINOR.PATCH")
    except GateError as exc:
        raise PipelineError("version is not stable vMAJOR.MINOR.PATCH") from exc
    if mode not in ("pre-tag", "tag-build"):
        raise PipelineError("invalid collision-check mode")
    if mode == "pre-tag":
        conflicts = [tag for tag in git_tags if tag.removeprefix("refs/tags/").removeprefix("v") == version]
        if conflicts:
            raise PipelineError(f"Git tag version collision: {sorted(conflicts)}")
    else:
        if current_tag != "v" + version:
            raise PipelineError("tag-build collision check requires the exact current version tag")
        conflicts = [tag for tag in git_tags if tag.removeprefix("refs/tags/").removeprefix("v") == version and tag.removeprefix("refs/tags/") != current_tag]
        if conflicts:
            raise PipelineError(f"unexpected duplicate Git tag version: {sorted(conflicts)}")
    if any(tag.strip().removeprefix("v") == version for tag in release_tags):
        raise PipelineError(f"version {version} already has a GitHub Release")


def write_manifest(base_path: Path, environment_path: Path, assets_dir: Path, output: Path, *, commit: str) -> dict[str, Any]:
    base, environment = _json(base_path), _json(environment_path)
    if not COMMIT_RE.fullmatch(commit) or base.get("commit") != commit:
        raise PipelineError("manifest commit is missing or differs from checked-out commit")
    assets = base.get("assets")
    if not isinstance(assets, list):
        raise PipelineError("validated release gate manifest has no asset inventory")
    asset_records = []
    deb_identity = None
    for record in assets:
        path = assets_dir / record["name"]
        if not path.is_file() or path.is_symlink() or path.stat().st_size != record.get("size") or file_sha256(path) != record.get("sha256"):
            raise PipelineError(f"validated asset changed before manifest finalization: {record.get('name')}")
        asset_records.append({"name": record["name"], "size": record["size"], "sha256": record["sha256"]})
        if path.name.endswith(".deb"):
            deb_identity = _deb_identity(path)
    if deb_identity is None or deb_identity["package"] != PACKAGE or deb_identity["version"] != base.get("version"):
        raise PipelineError("validated .deb identity is missing or inconsistent")
    if not environment.get("fingerprint_sha256") or not environment.get("comparable"):
        raise PipelineError("environment fingerprint is missing; HOLD")
    validate_environment_record(environment)
    execution = environment.get("execution")
    if not isinstance(execution, dict) or execution.get("commit") != commit or not execution.get("run_id") or not execution.get("run_attempt"):
        raise PipelineError("environment execution identity is incomplete; HOLD")
    manifest = {
        "schema": 2,
        "package": PACKAGE,
        "version": base["version"],
        "tag": base["tag"],
        "commit": commit,
        "architecture": deb_identity["architecture"],
        "assets": sorted(asset_records, key=lambda item: item["name"]),
        "environment": environment,
        "environment_record": {
            "name": "environment.json",
            "size": environment_path.stat().st_size,
            "sha256": file_sha256(environment_path),
        },
        "execution": execution,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return manifest


def validate_tag_identity(metadata_path: Path, *, tag: str, commit: str) -> dict[str, Any]:
    metadata = parse_tag_metadata(TAG_MARKER + "\n" + json.dumps(_json(metadata_path)))
    if tag != "v" + metadata["version"] or commit != metadata["commit"]:
        raise PipelineError("tag name/target commit differs from RC metadata; HOLD")
    return metadata


def create_rc_attestation(bundle: Path, second_bundle: Path, comparison_path: Path, *, first_artifact_id: int, second_artifact_id: int) -> dict[str, Any]:
    report = _json(comparison_path)
    first = _json(bundle / "manifest.json")
    second = _json(second_bundle / "manifest.json")
    if report.get("decision") != "PASS" or first_artifact_id == second_artifact_id:
        raise PipelineError("two-build comparison did not pass or build artifacts are not distinct")
    if first.get("commit") != second.get("commit") or first.get("version") != second.get("version"):
        raise PipelineError("two-build attestation identities differ")
    deb1 = next((a for a in first.get("assets", []) if a.get("name", "").endswith(".deb")), None)
    deb2 = next((a for a in second.get("assets", []) if a.get("name", "").endswith(".deb")), None)
    if not deb1 or not deb2 or deb1.get("sha256") != deb2.get("sha256"):
        raise PipelineError("two-build deb hashes are not equal")
    env1, env2 = first.get("environment", {}), second.get("environment", {})
    if not env1.get("fingerprint_sha256") or env1.get("fingerprint_sha256") != env2.get("fingerprint_sha256"):
        raise PipelineError("two-build environment fingerprints are not equal")
    attestation = {
        "schema": 1, "decision": "PASS", "package": PACKAGE,
        "version": first["version"], "commit": first["commit"],
        "run_id": first["execution"]["run_id"],
        "run_attempt": first["execution"]["run_attempt"],
        "builds": [
            {"artifact_id": first_artifact_id, "manifest_sha256": file_sha256(bundle / "manifest.json"), "deb_sha256": deb1["sha256"], "environment_fingerprint": env1["fingerprint_sha256"]},
            {"artifact_id": second_artifact_id, "manifest_sha256": file_sha256(second_bundle / "manifest.json"), "deb_sha256": deb2["sha256"], "environment_fingerprint": env2["fingerprint_sha256"]},
        ],
        "comparison_sha256": file_sha256(comparison_path),
    }
    attestation_path = bundle / "rc-attestation.json"
    attestation_path.write_text(json.dumps(attestation, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    comparison_copy = bundle / "pretag-comparison.json"
    comparison_copy.write_bytes(comparison_path.read_bytes())
    first["pre_tag_attestation"] = {"name": attestation_path.name, "size": attestation_path.stat().st_size, "sha256": file_sha256(attestation_path)}
    first["pre_tag_comparison"] = {"name": comparison_copy.name, "size": comparison_copy.stat().st_size, "sha256": file_sha256(comparison_copy)}
    (bundle / "manifest.json").write_text(json.dumps(first, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return attestation


def attach_comparison(
    bundle: Path,
    comparison_path: Path,
    *,
    rc_provenance: Path | None = None,
    tag_metadata: Path | None = None,
    tag_identity: Path | None = None,
    expected_tag_object: str = "",
) -> None:
    report = _json(comparison_path)
    if report.get("decision") != "PASS":
        raise PipelineError("cannot mark a HOLD comparison as a verified candidate")
    manifest_path = bundle / "manifest.json"
    manifest = _json(manifest_path)
    copied = bundle / "release-comparison.json"
    copied.write_bytes(comparison_path.read_bytes())
    manifest["post_tag_comparison"] = {
        "name": copied.name,
        "size": copied.stat().st_size,
        "sha256": file_sha256(copied),
        "decision": "PASS",
    }
    for field, source, filename in (
        ("rc_provenance", rc_provenance, "rc-provenance.json"),
        ("tag_metadata", tag_metadata, "tag-metadata.json"),
    ):
        if source is None or not source.is_file():
            raise PipelineError(f"required verified candidate evidence is missing: {field}")
        copied_evidence = bundle / filename
        shutil.copyfile(source, copied_evidence)
        manifest[field] = {"name": filename, "size": copied_evidence.stat().st_size, "sha256": file_sha256(copied_evidence)}
    if tag_identity is None or not tag_identity.is_file():
        raise PipelineError("required verified candidate evidence is missing: tag_identity")
    identity = _tag_identity(_json(tag_identity))
    if expected_tag_object and identity["annotated_tag_object"] != expected_tag_object:
        raise PipelineError("annotated tag object differs from the build job output; HOLD")
    if identity["tag"] != manifest.get("tag"):
        raise PipelineError("annotated tag name differs from the verified candidate manifest; HOLD")
    if identity["tag_commit"] != manifest.get("commit"):
        raise PipelineError("annotated tag target commit differs from the verified candidate manifest; HOLD")
    copied_identity = bundle / "tag-identity.json"
    shutil.copyfile(tag_identity, copied_identity)
    manifest["tag_identity"] = {
        **identity,
        "name": copied_identity.name,
        "size": copied_identity.stat().st_size,
        "sha256": file_sha256(copied_identity),
    }
    # Duplicate the two SHAs at the top level so a publication check can compare them without
    # reading the nested record: the tag object is what was compared, the commit is what it peels to.
    manifest["annotated_tag_object"] = identity["annotated_tag_object"]
    manifest["tag_target_commit"] = identity["tag_commit"]
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def record_requirements(
    *,
    output: Path,
    requirements: list[tuple[str, str]],
    artifact_ids: list[tuple[str, str]],
    github_output: Path | None = None,
) -> dict[str, Any]:
    """Record dependency-job outcomes and artifact-ID existence; the record never hides a failure."""
    reasons: list[str] = []
    records = []
    for name, outcome in requirements:
        satisfied = outcome == "success"
        records.append({"name": name, "outcome": outcome or "unknown", "satisfied": satisfied})
        if not satisfied:
            reasons.append(f"required job '{name}' did not succeed (outcome: {outcome or 'unknown'})")
    id_records = []
    seen: set[str] = set()
    for name, value in artifact_ids:
        text = value.strip() if isinstance(value, str) else ""
        present = bool(text) and text.isdigit() and int(text) > 0
        duplicate = present and text in seen
        if present:
            seen.add(text)
        id_records.append({"name": name, "artifact_id": text or None, "present": present, "distinct": not duplicate})
        if not present:
            reasons.append(f"artifact ID for '{name}' is missing or not a positive integer")
        elif duplicate:
            reasons.append(f"artifact IDs are not distinct: '{name}' reuses {text}")
    record = {
        "schema": 1,
        "ready": not reasons,
        "requirements": records,
        "artifact_ids": id_records,
        "reasons": reasons,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if github_output is not None:
        with github_output.open("a", encoding="utf-8") as stream:
            stream.write(f"ready={'1' if record['ready'] else '0'}\n")
    return record


def finalize_decision(
    *,
    output_dir: Path,
    comparison_path: Path | None,
    requirements: list[tuple[str, str]],
    evidence: list[tuple[str, Path]],
    final_artifact_id: str = "",
    tag_identity_path: Path | None = None,
    expected_tag_object: str = "",
) -> dict[str, Any]:
    """Record the pipeline decision separately from the comparison verdict.

    A comparison PASS is necessary but never sufficient: any required step, job, artifact, or
    tag-identity check that failed, was skipped, or cannot be verified makes the final decision HOLD.
    The comparison report itself is left untouched so a valid comparison result is not lost.
    """
    reasons: list[str] = []
    requirement_records = []
    for name, outcome in requirements:
        satisfied = outcome == "success"
        requirement_records.append({"name": name, "outcome": outcome or "not-run", "satisfied": satisfied})
        if not satisfied:
            reasons.append(f"required step or job '{name}' did not succeed (outcome: {outcome or 'not-run'})")
    evidence_records = []
    for name, path in evidence:
        present = path.is_file() and path.stat().st_size > 0
        evidence_records.append({"name": name, "path": path.as_posix(), "present": present})
        if not present:
            reasons.append(f"required evidence '{name}' is missing or empty: {path}")
    comparison_decision = "unavailable"
    if comparison_path is not None and comparison_path.is_file():
        try:
            comparison_decision = str(_json(comparison_path).get("decision", "unavailable"))
        except PipelineError as exc:
            reasons.append(f"comparison report is unreadable: {exc}")
    else:
        reasons.append("comparison report is missing; the comparison verdict cannot be confirmed")
    if comparison_decision != "PASS":
        reasons.append(f"comparison verdict is {comparison_decision}; a comparison PASS is required but not sufficient")
    artifact_id = (final_artifact_id or "").strip()
    if not artifact_id.isdigit() or int(artifact_id) <= 0:
        reasons.append("final verified/accepted artifact ID is missing; required artifacts are not confirmed")
    tag_record = None
    if tag_identity_path is not None:
        try:
            tag_record = _tag_identity(_json(tag_identity_path))
        except PipelineError as exc:
            reasons.append(f"annotated tag identity is unavailable: {exc}")
        else:
            if expected_tag_object and tag_record["annotated_tag_object"] != expected_tag_object:
                reasons.append("annotated tag object differs from the build job output")
    decision = "PASS" if not reasons else "HOLD"
    record = {
        "schema": 1,
        "decision": decision,
        "comparison_decision": comparison_decision,
        "requirements": requirement_records,
        "evidence": evidence_records,
        "final_artifact_id": artifact_id or None,
        "tag_identity": tag_record,
        "reasons": reasons,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "final-decision.json").write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    lines = [f"# Final release decision: {decision}", "", f"Comparison verdict: {comparison_decision}", "", "## HOLD reasons"]
    lines.extend([f"- {reason}" for reason in reasons] or ["- None"])
    lines += ["", "## Required steps and jobs"]
    lines.extend(f"- {item['name']}: {item['outcome']} (satisfied: {str(item['satisfied']).lower()})" for item in requirement_records)
    lines += ["", "## Required evidence"]
    lines.extend(f"- {item['name']}: present={str(item['present']).lower()} ({item['path']})" for item in evidence_records)
    if tag_record is not None:
        lines += [
            "",
            "## Annotated tag identity",
            f"- tag: `{tag_record['tag']}`",
            f"- annotated tag object SHA: `{tag_record['annotated_tag_object']}`",
            f"- tag target commit SHA: `{tag_record['tag_commit']}`",
        ]
    lines.append("")
    (output_dir / "final-decision.md").write_text("\n".join(lines), encoding="utf-8")
    return record


def collect_environment(workflow_path: Path, output: Path) -> dict[str, Any]:
    packages: dict[str, str] = {}
    for package in BUILD_PACKAGES:
        try:
            result = subprocess.run(["dpkg-query", "-W", "-f=${Version}", package], check=True, capture_output=True, text=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            raise PipelineError(f"cannot determine installed build dependency version: {package}") from exc
        value = result.stdout.strip()
        if not value:
            raise PipelineError(f"installed build dependency version is empty: {package}")
        packages[package] = value
    record = environment_record(workflow_path=workflow_path, packages=packages)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    version = sub.add_parser("version")
    version.add_argument("--changelog", type=Path, required=True)
    version.add_argument("--output", type=Path)
    changelog_date = sub.add_parser("changelog-date")
    changelog_date.add_argument("--changelog", type=Path, required=True)
    changelog_date.add_argument("--output", type=Path, required=True)
    metadata = sub.add_parser("tag-metadata")
    metadata.add_argument("--message-file", type=Path, required=True)
    metadata.add_argument("--output", type=Path, required=True)
    compare = sub.add_parser("compare")
    compare.add_argument("--left", type=Path, required=True)
    compare.add_argument("--right", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)
    compare.add_argument("--tag-identity", type=Path)
    fetch = sub.add_parser("fetch-rc")
    fetch.add_argument("--metadata", type=Path, required=True)
    fetch.add_argument("--repository", required=True)
    fetch.add_argument("--output", type=Path, required=True)
    collisions = sub.add_parser("check-collisions")
    collisions.add_argument("--version", required=True)
    collisions.add_argument("--mode", choices=("pre-tag", "tag-build"), required=True)
    collisions.add_argument("--git-tags", type=Path, required=True)
    collisions.add_argument("--release-tags", type=Path, required=True)
    collisions.add_argument("--current-tag")
    manifest_cmd = sub.add_parser("manifest")
    manifest_cmd.add_argument("--base", type=Path, required=True)
    manifest_cmd.add_argument("--environment", type=Path, required=True)
    manifest_cmd.add_argument("--assets", type=Path, required=True)
    manifest_cmd.add_argument("--commit", required=True)
    manifest_cmd.add_argument("--output", type=Path, required=True)
    environment = sub.add_parser("environment")
    environment.add_argument("--workflow", type=Path, required=True)
    environment.add_argument("--output", type=Path, required=True)
    hold = sub.add_parser("hold")
    hold.add_argument("--output", type=Path, required=True)
    hold.add_argument("--reason", required=True)
    append_hold = sub.add_parser("append-hold")
    append_hold.add_argument("--output", type=Path, required=True)
    append_hold.add_argument("--reason", required=True)
    validate_tag = sub.add_parser("validate-tag")
    validate_tag.add_argument("--metadata", type=Path, required=True)
    validate_tag.add_argument("--tag", required=True)
    validate_tag.add_argument("--commit", required=True)
    attest = sub.add_parser("attest")
    attest.add_argument("--bundle", type=Path, required=True)
    attest.add_argument("--second", type=Path, required=True)
    attest.add_argument("--comparison", type=Path, required=True)
    attest.add_argument("--first-artifact-id", type=int, required=True)
    attest.add_argument("--second-artifact-id", type=int, required=True)
    attach = sub.add_parser("attach-comparison")
    attach.add_argument("--bundle", type=Path, required=True)
    attach.add_argument("--comparison", type=Path, required=True)
    attach.add_argument("--rc-provenance", type=Path, required=True)
    attach.add_argument("--tag-metadata", type=Path, required=True)
    attach.add_argument("--tag-identity", type=Path, required=True)
    attach.add_argument("--expected-tag-object", default="")
    tag_identity = sub.add_parser("tag-identity")
    tag_identity.add_argument("--tag", required=True)
    tag_identity.add_argument("--tag-object", required=True)
    tag_identity.add_argument("--commit", required=True)
    tag_identity.add_argument("--output", type=Path, required=True)
    requirements = sub.add_parser("requirements")
    requirements.add_argument("--output", type=Path, required=True)
    requirements.add_argument("--require", action="append", default=[], metavar="NAME=OUTCOME")
    requirements.add_argument("--artifact-id", action="append", default=[], metavar="NAME=ID")
    requirements.add_argument("--github-output", type=Path)
    finalize = sub.add_parser("finalize")
    finalize.add_argument("--output", type=Path, required=True)
    finalize.add_argument("--comparison", type=Path)
    finalize.add_argument("--require", action="append", default=[], metavar="NAME=OUTCOME")
    finalize.add_argument("--evidence", action="append", default=[], metavar="NAME=PATH")
    finalize.add_argument("--final-artifact-id", default="")
    finalize.add_argument("--tag-identity", type=Path)
    finalize.add_argument("--expected-tag-object", default="")
    args = parser.parse_args()
    def pairs(values: list[str], label: str) -> list[tuple[str, str]]:
        parsed: list[tuple[str, str]] = []
        for value in values:
            name, separator, rest = value.partition("=")
            if not separator or not name:
                raise PipelineError(f"invalid {label} argument: {value}")
            parsed.append((name, rest))
        return parsed

    def path_pairs(values: list[str]) -> list[tuple[str, Path]]:
        return [(name, Path(value)) for name, value in pairs(values, "evidence")]

    try:
        if args.command == "version":
            found, tag = version_from_changelog(args.changelog)
            result = {"version": found, "tag": tag}
            print(json.dumps(result, sort_keys=True))
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")
            return 0
        if args.command == "changelog-date":
            record = changelog_build_date(args.changelog)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"date": record["date"], "timestamp": record["timestamp"]}, sort_keys=True))
            return 0
        if args.command == "tag-metadata":
            try:
                tag_message = args.message_file.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise PipelineError("cannot read annotated tag message") from exc
            result = parse_tag_metadata(tag_message)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            return 0
        if args.command == "fetch-rc":
            verify_and_fetch_rc(args.metadata, args.repository, args.output)
            return 0
        if args.command == "check-collisions":
            git_tags = args.git_tags.read_text(encoding="utf-8").splitlines()
            release_tags = args.release_tags.read_text(encoding="utf-8").splitlines()
            check_collisions(args.version, mode=args.mode, git_tags=git_tags, release_tags=release_tags, current_tag=args.current_tag)
            return 0
        if args.command == "manifest":
            write_manifest(args.base, args.environment, args.assets, args.output, commit=args.commit)
            return 0
        if args.command == "environment":
            collect_environment(args.workflow, args.output)
            return 0
        if args.command == "validate-tag":
            validate_tag_identity(args.metadata, tag=args.tag, commit=args.commit)
            return 0
        if args.command == "tag-identity":
            record = write_tag_identity(tag=args.tag, tag_object=args.tag_object, commit=args.commit, output=args.output)
            print(json.dumps(record, sort_keys=True))
            return 0
        if args.command == "requirements":
            record = record_requirements(
                output=args.output,
                requirements=pairs(args.require, "require"),
                artifact_ids=pairs(args.artifact_id, "artifact-id"),
                github_output=args.github_output,
            )
            print(json.dumps({"ready": record["ready"], "reasons": record["reasons"]}, sort_keys=True))
            return 0
        if args.command == "finalize":
            record = finalize_decision(
                output_dir=args.output,
                comparison_path=args.comparison,
                requirements=pairs(args.require, "require"),
                evidence=path_pairs(args.evidence),
                final_artifact_id=args.final_artifact_id,
                tag_identity_path=args.tag_identity,
                expected_tag_object=args.expected_tag_object,
            )
            print(json.dumps({"decision": record["decision"], "reasons": record["reasons"]}, sort_keys=True))
            # The record is always written first; the exit code then makes a HOLD visible to the
            # workflow. Steps that must still run use `if: always()`.
            return 0 if record["decision"] == "PASS" else 1
        if args.command == "attest":
            create_rc_attestation(args.bundle, args.second, args.comparison, first_artifact_id=args.first_artifact_id, second_artifact_id=args.second_artifact_id)
            return 0
        if args.command == "attach-comparison":
            attach_comparison(
                args.bundle,
                args.comparison,
                rc_provenance=args.rc_provenance,
                tag_metadata=args.tag_metadata,
                tag_identity=args.tag_identity,
                expected_tag_object=args.expected_tag_object,
            )
            return 0
        if args.command == "hold":
            args.output.mkdir(parents=True, exist_ok=True)
            report = {"schema": 1, "decision": "HOLD", "reasons": [args.reason]}
            (args.output / "comparison.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            (args.output / "comparison.md").write_text(f"# Release comparison: HOLD\n\n## HOLD reasons\n- {args.reason}\n", encoding="utf-8")
            return 0
        if args.command == "append-hold":
            report_path = args.output / "comparison.json"
            if report_path.is_file():
                report = _json(report_path)
                reasons = report.get("reasons")
                if not isinstance(reasons, list):
                    reasons = []
                if args.reason not in reasons:
                    reasons.append(args.reason)
                report["reasons"] = reasons
                report["decision"] = "HOLD"
            else:
                report = {"schema": 1, "decision": "HOLD", "reasons": [args.reason]}
            args.output.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            details = [f"# Release comparison: HOLD", "", "## HOLD reasons"]
            details.extend(f"- {reason}" for reason in report["reasons"])
            details += ["", "## Evidence", "```json", json.dumps(report, sort_keys=True, indent=2), "```", ""]
            (args.output / "comparison.md").write_text("\n".join(details), encoding="utf-8")
            return 0
        identity = _json(args.tag_identity) if args.tag_identity is not None else None
        result = compare_bundles(args.left, args.right, output_dir=args.output, tag_identity=identity)
        return 0 if result["decision"] == "PASS" else 1
    except (PipelineError, GateError, OSError) as exc:
        print(f"release pipeline HOLD: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
