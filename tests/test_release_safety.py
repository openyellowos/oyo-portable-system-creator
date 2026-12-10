import unittest
from subprocess import CalledProcessError
from unittest.mock import patch

from scripts.verify_release_safety import (
    SafetyError,
    resolve_remote_tag,
    verify_remote_tag,
)


COMMIT_A = "a" * 40
COMMIT_B = "b" * 40
TAG_OBJECT_A = "c" * 40
TAG_OBJECT_B = "d" * 40
TAG_OBJECT_C = "e" * 40
TAG = "v1.2.3"
REPOSITORY = "openyellowos/oyo-portable-system-creator"
REF_ENDPOINT = f"repos/{REPOSITORY}/git/ref/tags/{TAG}"


class FakeGitHub:
    def __init__(self, *, ref_object=None, tags=None):
        self.ref = {
            "ref": f"refs/tags/{TAG}",
            "object": ref_object or {"sha": TAG_OBJECT_A, "type": "tag"},
        }
        self.tags = (
            {
                TAG_OBJECT_A: {"object": {"sha": COMMIT_A, "type": "commit"}},
                TAG_OBJECT_B: {"object": {"sha": COMMIT_B, "type": "commit"}},
                TAG_OBJECT_C: {"object": {"sha": TAG_OBJECT_A, "type": "tag"}},
            }
            if tags is None
            else tags
        )
        self.fail_endpoint = None
        self.deleted_tag = False
        self.calls = []

    def get(self, endpoint):
        self.calls.append(endpoint)
        if endpoint == self.fail_endpoint:
            raise SafetyError("injected GitHub API read failure")
        if endpoint == REF_ENDPOINT:
            return None if self.deleted_tag else self.ref
        prefix = f"repos/{REPOSITORY}/git/tags/"
        if endpoint.startswith(prefix):
            return self.tags.get(endpoint.removeprefix(prefix))
        raise AssertionError(f"unexpected GitHub API request: {endpoint}")


class ReleaseSafetyTests(unittest.TestCase):
    def test_unchanged_annotated_tag_resolves_to_expected_object_and_commit(self):
        github = FakeGitHub()
        verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)
        self.assertEqual(github.calls, [REF_ENDPOINT, f"repos/{REPOSITORY}/git/tags/{TAG_OBJECT_A}"])

    def test_unchanged_nested_annotated_tag_is_peeled_to_commit(self):
        github = FakeGitHub(ref_object={"sha": TAG_OBJECT_C, "type": "tag"})
        self.assertEqual(resolve_remote_tag(REPOSITORY, TAG, github.get), (TAG_OBJECT_C, COMMIT_A))
        verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_C, github.get)
        self.assertIn(f"repos/{REPOSITORY}/git/tags/{TAG_OBJECT_C}", github.calls)
        self.assertIn(f"repos/{REPOSITORY}/git/tags/{TAG_OBJECT_A}", github.calls)

    def test_remote_move_before_candidate_staging_is_rejected(self):
        github = FakeGitHub(ref_object={"sha": TAG_OBJECT_B, "type": "tag"})
        with self.assertRaisesRegex(SafetyError, "tag object changed"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_remote_move_between_build_checks_is_rejected_at_the_later_check(self):
        github = FakeGitHub()
        verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)
        github.ref["object"] = {"sha": TAG_OBJECT_B, "type": "tag"}
        with self.assertRaisesRegex(SafetyError, "tag object changed"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_tag_moved_after_last_check_cannot_enable_automatic_publication(self):
        # This test's gate is structural: after staging an Actions artifact,
        # this workflow contains no Release-create or Release-publish operation.
        from pathlib import Path

        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "build-release.yml"
        ).read_text(encoding="utf-8")
        github = FakeGitHub()
        verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)
        github.ref["object"] = {"sha": TAG_OBJECT_B, "type": "tag"}
        self.assertNotEqual(resolve_remote_tag(REPOSITORY, TAG, github.get), (TAG_OBJECT_A, COMMIT_A))
        self.assertNotIn('"draft": false', workflow)
        self.assertNotIn("draft=false", workflow)
        self.assertNotIn("/releases\"", workflow)
        self.assertNotIn("contents: write", workflow)

    def test_deleted_tag_is_rejected(self):
        github = FakeGitHub()
        github.deleted_tag = True
        with self.assertRaisesRegex(SafetyError, "missing or unexpected tag ref"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_annotated_tag_ref_moved_to_another_tag_object_is_rejected(self):
        github = FakeGitHub(
            ref_object={"sha": TAG_OBJECT_B, "type": "tag"},
            tags={TAG_OBJECT_B: {"object": {"sha": COMMIT_B, "type": "commit"}}},
        )
        with self.assertRaisesRegex(SafetyError, "tag object changed"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_same_commit_different_annotated_tag_message_is_rejected(self):
        github = FakeGitHub(
            ref_object={"sha": TAG_OBJECT_B, "type": "tag"},
            tags={TAG_OBJECT_B: {"object": {"sha": COMMIT_A, "type": "commit"}}},
        )
        with self.assertRaisesRegex(SafetyError, "tag object changed"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_lightweight_tag_ref_is_rejected(self):
        github = FakeGitHub(ref_object={"sha": COMMIT_A, "type": "commit"})
        with self.assertRaisesRegex(SafetyError, "not an annotated tag"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_annotated_tag_that_peels_to_noncommit_is_rejected(self):
        github = FakeGitHub(
            ref_object={"sha": TAG_OBJECT_A, "type": "tag"},
            tags={TAG_OBJECT_A: {"object": {"sha": TAG_OBJECT_B, "type": "tree"}}},
        )
        with self.assertRaisesRegex(SafetyError, "unsupported object type"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_remote_tag_api_failure_is_rejected(self):
        github = FakeGitHub()
        github.fail_endpoint = REF_ENDPOINT
        with self.assertRaisesRegex(SafetyError, "API read failure"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_annotated_object_api_failure_or_missing_object_is_rejected(self):
        for fail in (True, False):
            with self.subTest(fail=fail):
                github = FakeGitHub(ref_object={"sha": TAG_OBJECT_A, "type": "tag"}, tags={})
                if fail:
                    github.fail_endpoint = f"repos/{REPOSITORY}/git/tags/{TAG_OBJECT_A}"
                with self.assertRaises(SafetyError):
                    verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_unexpected_ref_sha_object_type_and_cycle_fail_closed(self):
        cases = [
            {"ref": "refs/tags/v9.9.9", "object": {"sha": COMMIT_A, "type": "commit"}},
            {"ref": f"refs/tags/{TAG}", "object": {"sha": "bad", "type": "commit"}},
            {"ref": f"refs/tags/{TAG}", "object": {"sha": COMMIT_A, "type": "tree"}},
        ]
        for ref in cases:
            with self.subTest(ref=ref):
                github = FakeGitHub()
                github.ref = ref
                with self.assertRaises(SafetyError):
                    verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

        cyclic = FakeGitHub(
            ref_object={"sha": TAG_OBJECT_A, "type": "tag"},
            tags={TAG_OBJECT_A: {"object": {"sha": TAG_OBJECT_A, "type": "tag"}}},
        )
        with self.assertRaisesRegex(SafetyError, "cycle detected"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, cyclic.get)

    def test_invalid_ref_payload_is_rejected(self):
        for payload in (None, [], {"ref": f"refs/tags/{TAG}"}):
            with self.subTest(payload=payload):
                github = FakeGitHub()
                github.ref = payload
                with self.assertRaises(SafetyError):
                    verify_remote_tag(REPOSITORY, TAG, COMMIT_A, TAG_OBJECT_A, github.get)

    def test_annotated_tag_nesting_over_limit_is_rejected(self):
        depth = 17
        tags = {}
        for index in range(depth):
            object_sha = f"{index + 1:040x}"
            next_sha = f"{index + 2:040x}" if index + 1 < depth else COMMIT_A
            next_type = "tag" if index + 1 < depth else "commit"
            tags[object_sha] = {"object": {"sha": next_sha, "type": next_type}}
        first_object = f"{1:040x}"
        github = FakeGitHub(ref_object={"sha": first_object, "type": "tag"}, tags=tags)
        with self.assertRaisesRegex(SafetyError, "nesting exceeds"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A, first_object, github.get)

    def test_invalid_tag_or_expected_commit_is_rejected(self):
        github = FakeGitHub()
        with self.assertRaisesRegex(SafetyError, "invalid release tag"):
            verify_remote_tag(REPOSITORY, "release-candidate", COMMIT_A, TAG_OBJECT_A, github.get)
        with self.assertRaisesRegex(SafetyError, "expected commit"):
            verify_remote_tag(REPOSITORY, TAG, "not-a-full-sha", TAG_OBJECT_A, github.get)
        with self.assertRaisesRegex(SafetyError, "expected commit"):
            verify_remote_tag(REPOSITORY, TAG, COMMIT_A.upper(), TAG_OBJECT_A, github.get)

    def test_cli_wraps_transport_and_json_failures_without_leaking_details(self):
        with patch("scripts.verify_release_safety.subprocess.run") as run:
            run.return_value.stdout = "not-json"
            with self.assertRaisesRegex(SafetyError, "GitHub API read failed"):
                from scripts.verify_release_safety import gh_api_get

                gh_api_get(REF_ENDPOINT)
            run.side_effect = OSError("network failure")
            with self.assertRaisesRegex(SafetyError, "GitHub API read failed"):
                gh_api_get(REF_ENDPOINT)
            run.side_effect = CalledProcessError(1, ["gh", "api"])
            with self.assertRaisesRegex(SafetyError, "GitHub API read failed"):
                gh_api_get(REF_ENDPOINT)


if __name__ == "__main__":
    unittest.main()
