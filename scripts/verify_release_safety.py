#!/usr/bin/env python3
"""Fail-closed check that a live GitHub tag still resolves to the expected commit."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable


SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
RELEASE_TAG_RE = re.compile(r"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$")
MAX_ANNOTATED_TAG_DEPTH = 16


class SafetyError(ValueError):
    """A live GitHub tag is missing or unverifiable."""


def _sha(value: object, description: str) -> str:
    if not isinstance(value, str) or not SHA_RE.fullmatch(value):
        raise SafetyError(f"invalid {description} SHA from GitHub")
    return value


def resolve_remote_tag(
    repository: str,
    tag: str,
    api_get: Callable[[str], object],
) -> tuple[str, str]:
    """Return (outer annotated tag object SHA, peeled commit SHA)."""
    if not RELEASE_TAG_RE.fullmatch(tag):
        raise SafetyError(f"invalid release tag: {tag!r}")
    ref = api_get(f"repos/{repository}/git/ref/tags/{tag}")
    if not isinstance(ref, dict) or ref.get("ref") != f"refs/tags/{tag}":
        raise SafetyError("GitHub returned a missing or unexpected tag ref")
    obj = ref.get("object")
    if not isinstance(obj, dict) or obj.get("type") != "tag":
        raise SafetyError("live release ref is not an annotated tag")
    outer_tag_sha = _sha(obj.get("sha"), "annotated tag object")
    seen: set[str] = set()
    for _ in range(MAX_ANNOTATED_TAG_DEPTH + 1):
        if not isinstance(obj, dict):
            raise SafetyError("GitHub tag ref has no valid object")
        object_sha = _sha(obj.get("sha"), "tag object")
        object_type = obj.get("type")
        if object_type == "commit":
            return outer_tag_sha, object_sha
        if object_type != "tag":
            raise SafetyError(
                f"GitHub release tag resolves to unsupported object type {object_type!r}"
            )
        if object_sha in seen:
            raise SafetyError("cycle detected while peeling annotated tag objects")
        seen.add(object_sha)
        tag_object = api_get(f"repos/{repository}/git/tags/{object_sha}")
        if not isinstance(tag_object, dict):
            raise SafetyError("GitHub returned an invalid annotated tag object")
        obj = tag_object.get("object")
    raise SafetyError("annotated tag nesting exceeds the supported limit")


def verify_remote_tag(
    repository: str,
    tag: str,
    expected_commit: str,
    expected_tag_object: str,
    api_get: Callable[[str], object],
) -> None:
    if not SHA_RE.fullmatch(expected_commit):
        raise SafetyError("expected commit is not a full lowercase Git SHA")
    if not SHA_RE.fullmatch(expected_tag_object):
        raise SafetyError("expected annotated tag object is not a full lowercase Git SHA")
    remote_tag_object, remote_commit = resolve_remote_tag(repository, tag, api_get)
    if remote_tag_object != expected_tag_object:
        raise SafetyError(
            f"live annotated tag object changed: expected {expected_tag_object}, found {remote_tag_object}"
        )
    if remote_commit != expected_commit:
        raise SafetyError(
            f"live GitHub tag target changed: expected {expected_commit}, found {remote_commit}"
        )


def gh_api_get(endpoint: str) -> object:
    env = os.environ.copy()
    command = ["gh", "api", endpoint]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, env=env)
        return json.loads(result.stdout)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        # Do not echo subprocess diagnostics, which could contain environment details.
        raise SafetyError(f"GitHub API read failed for {endpoint}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="owner/repository")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-tag-object", required=True)
    args = parser.parse_args()
    try:
        verify_remote_tag(args.repository, args.tag, args.expected_commit, args.expected_tag_object, gh_api_get)
    except SafetyError as exc:
        print(f"Release safety check failed: {exc}", file=sys.stderr)
        return 1
    print(f"Live remote annotated tag {args.tag} object {args.expected_tag_object} resolves to {args.expected_commit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
