import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "build-release.yml"


def job_section(source, name):
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [A-Za-z_][A-Za-z0-9_-]*:\n|\Z)",
        source,
    )
    if not match:
        raise AssertionError(f"workflow job {name!r} is missing")
    return match.group(1)


class ReleaseWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW.read_text(encoding="utf-8")

    def test_only_candidate_validation_job_exists(self):
        jobs = re.findall(r"(?m)^  ([A-Za-z_][A-Za-z0-9_-]*):$", self.source.split("jobs:", 1)[1])
        self.assertEqual(jobs, ["build_validate"])

    def test_tag_commit_is_pinned_and_lightweight_or_annotated_ref_is_resolved(self):
        build = job_section(self.source, "build_validate")
        resolver = 'git rev-parse --verify "$GITHUB_REF^{commit}"'
        self.assertIn(resolver, build)
        self.assertIn('[[ "$tag_commit" == "$checkout_commit" ]]', build)
        self.assertIn('[[ "$tag_commit" == "$GITHUB_SHA" ]]', build)
        self.assertGreaterEqual(build.count("scripts/verify_release_safety.py"), 2)

    def test_tests_compile_package_gate_and_remote_tag_recheck_precede_artifact_upload(self):
        build = job_section(self.source, "build_validate")
        tests = build.index("Run offline unit tests")
        compile_step = build.index("Compile Python")
        build_step = build.index("Build Debian source and binary packages")
        gate_step = build.index("Validate package identity and checksums")
        recheck_step = build.index("Recheck live tag before staging candidate")
        upload_step = build.index("Upload validated release candidate")
        self.assertIn("scripts/run_release_tests.py", build)
        self.assertIn("python3-pyqt6 rsync", build)
        self.assertLess(tests, compile_step)
        self.assertLess(compile_step, build_step)
        self.assertLess(build_step, gate_step)
        self.assertLess(gate_step, recheck_step)
        self.assertLess(recheck_step, upload_step)
        self.assertNotIn("continue-on-error: true", build)
        self.assertNotIn("|| true", build)

    def test_workflow_has_no_write_permission_or_release_mutation_path(self):
        self.assertRegex(self.source, r"(?m)^permissions:\n  contents: read$")
        self.assertNotIn("contents: write", self.source)
        self.assertNotIn("write-all", self.source)
        self.assertNotRegex(self.source, r"(?i)gh api\s+--method\s+(POST|PATCH|DELETE)")
        self.assertNotIn("draft=false", self.source)
        self.assertNotIn("curl --request POST", self.source)
        self.assertNotIn("RELEASE_RULESET_AUDIT_TOKEN", self.source)

    def test_checkout_does_not_persist_write_credentials(self):
        build = job_section(self.source, "build_validate")
        self.assertIn("contents: read", build)
        self.assertIn("persist-credentials: false", build)
        self.assertNotIn("contents: write", build)

    def test_candidate_artifact_is_unique_to_run_and_expires(self):
        build = job_section(self.source, "build_validate")
        self.assertIn("name: release-candidate-${{ github.run_id }}-${{ github.run_attempt }}", build)
        self.assertIn("path: release-bundle/", build)
        self.assertIn("retention-days: 7", build)

    def test_candidate_is_artifact_only_and_admin_gate_is_explicit(self):
        build = job_section(self.source, "build_validate")
        upload = build.index("Upload validated release candidate")
        summary = build.index("Require administrator review before any Release operation")
        self.assertLess(upload, summary)
        self.assertIn(
            "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02",
            build,
        )
        self.assertIn("if-no-files-found: error", build)
        self.assertIn("no GitHub Release was created or published", build)
        self.assertIn("current remote tag still peels to the build commit", build)
        self.assertIn("Active tag Ruleset", build)
        self.assertIn("no bypass actors", build)
        self.assertIn("Do not publish if either check is unavailable or fails", build)

    def test_unverified_ruleset_metadata_is_not_used_as_a_publication_gate(self):
        safety_script = (ROOT / "scripts" / "verify_release_safety.py").read_text(encoding="utf-8")
        self.assertNotIn("GraphQL", self.source)
        self.assertNotIn("rulesets", self.source)
        self.assertNotIn("bypassActors", safety_script)
        self.assertNotIn("gh_graphql", safety_script)
        docs = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        self.assertIn("does not specify the authorization", docs)
        self.assertIn("**not** create a GitHub Release", docs)


if __name__ == "__main__":
    unittest.main()
