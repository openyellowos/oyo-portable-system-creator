import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
RC = (WORKFLOWS / "build-rc.yml").read_text(encoding="utf-8")
RELEASE = (WORKFLOWS / "build-release.yml").read_text(encoding="utf-8")
COMMON = (WORKFLOWS / "release-build.yml").read_text(encoding="utf-8")


class ReleaseWorkflowTests(unittest.TestCase):
    def test_rc_and_tag_callers_use_one_common_build_implementation(self):
        self.assertIn("uses: ./.github/workflows/release-build.yml", RC)
        self.assertIn("uses: ./.github/workflows/release-build.yml", RELEASE)
        self.assertIn("workflow_call:", COMMON)
        self.assertEqual(COMMON.count("runs-on: ubuntu-24.04"), 1)
        self.assertNotIn("ubuntu-latest", RC + RELEASE + COMMON)
        self.assertNotIn("runs-on:", RC.split("  build_a:", 1)[1].split("  compare:", 1)[0])
        self.assertNotIn("runs-on:", RELEASE.split("  build:", 1)[1].split("  compare:", 1)[0])

    def test_rc_resolves_once_then_uses_two_distinct_clean_build_jobs(self):
        self.assertIn("Resolve source commit once", RC)
        for job, slot in (("build_a", "a"), ("build_b", "b")):
            self.assertIn(f"  {job}:\n    name: Independent clean RC build {slot.upper()}\n    needs: resolve", RC)
            self.assertIn("ref: ${{ needs.resolve.outputs.commit }}", RC)
            self.assertIn(f"slot: {slot}", RC)
        self.assertIn("    if: always()\n    runs-on: ubuntu-24.04", RC.split("  compare:", 1)[1])
        self.assertIn("artifact-ids:", RC)
        self.assertIn("scripts/release_pipeline.py compare", RC)
        self.assertIn("scripts/release_pipeline.py attest", RC)
        self.assertIn("if: always()", RC)

    def test_common_build_keeps_all_required_shared_stages_and_fixed_runner(self):
        stages = (
            "actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09",
            "scripts/release_pipeline.py version", "check-collisions", "scripts/release_pipeline.py environment", "scripts/run_release_tests.py",
            "compileall", "dpkg-buildpackage -us -uc", "scripts/release_gate.py",
            "scripts/release_pipeline.py manifest", "scripts/verify_release_safety.py",
        )
        for stage in stages:
            self.assertIn(stage, COMMON)
        self.assertIn("dpkg-query", (ROOT / "scripts" / "release_pipeline.py").read_text(encoding="utf-8"))
        self.assertIn("persist-credentials: false", COMMON)
        self.assertIn("retention-days: 90", COMMON)
        self.assertIn("name: unverified-${{ inputs.mode }}-build-", COMMON)

    def test_environment_evidence_is_staged_only_after_native_source_package_build(self):
        environment_step = COMMON.index('--output "$RUNNER_TEMP/environment.json"')
        package_step = COMMON.index("dpkg-buildpackage -us -uc")
        stage_step = COMMON.index('cp -- "$RUNNER_TEMP/environment.json" release-bundle/environment.json')
        self.assertLess(environment_step, package_step)
        self.assertLess(package_step, stage_step)
        self.assertNotIn("--output release-bundle/environment.json", COMMON)
        self.assertIn('cp -- "$RUNNER_TEMP/environment.json" release-bundle/environment.json', COMMON)
        self.assertIn("workflow source $workflow_sha differs from checked-out source $commit", COMMON)

    def test_version_is_dynamic_and_collision_modes_are_distinct(self):
        all_workflows = RC + RELEASE + COMMON
        self.assertNotRegex(all_workflows, r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)")
        self.assertIn("--version", COMMON)
        self.assertIn("mode=pre-tag", COMMON)  # constructed from a checked mode variable
        self.assertIn("mode=tag-build", COMMON)
        self.assertIn("--current-tag", COMMON)
        self.assertIn("git/matching-refs/tags/v", COMMON)
        self.assertIn("releases?per_page=100", COMMON)
        self.assertIn("3.0 (native)", (ROOT / "scripts" / "release_pipeline.py").read_text())

    def test_tag_workflow_verifies_annotated_rc_and_never_publishes(self):
        self.assertIn("tags: [\"v*\"]", RELEASE)
        self.assertIn("actions: read", RELEASE)
        compare = RELEASE.split("  compare:", 1)[1]
        self.assertIn("permissions:\n      contents: read\n      actions: read", compare)
        self.assertIn("persist-credentials: false", RELEASE)
        self.assertIn("fetch-rc", RELEASE)
        self.assertIn("tag-metadata", RELEASE)
        self.assertIn("release-comparison-", RELEASE)
        self.assertIn("if: always()", compare)
        for text in (RC, RELEASE, COMMON):
            self.assertNotIn("contents: write", text)
            self.assertNotIn("continue-on-error: true", text)
            self.assertNotIn("|| true", text)
            self.assertNotRegex(text, r"(?i)gh\s+api\s+--method\s+(POST|PATCH|DELETE)")
            self.assertNotRegex(text, r"(?i)gh\s+release\s+(create|upload|edit)")
        self.assertIn("verified-release-candidate-", RELEASE)
        self.assertIn("name: unverified-${{ inputs.mode }}-build-", COMMON)
        self.assertIn("--expected-tag-object", RELEASE + COMMON)
        self.assertIn('"${{ steps.fetchrc.outcome }}" != "success"', RELEASE)
        self.assertIn('--require "fetch_rc=${{ steps.fetchrc.outcome }}"', RELEASE)
        self.assertIn("prerequisite failed or was skipped", RELEASE)
        self.assertIn("id: finalref\n        if: success() && steps.compare.outputs.decision == 'PASS'", RELEASE)
        self.assertIn("if: success() && steps.compare.outputs.decision == 'PASS' && steps.finalref.outcome == 'success'", RELEASE)
        self.assertIn("accepted-rc-binding.json", RELEASE)

    def test_original_annotated_tag_object_is_bound_across_build_and_compare_jobs(self):
        # A same-commit replacement annotation must not be silently re-pinned
        # by the compare job after the build job already verified the original.
        self.assertIn("tag_object: ${{ steps.identity.outputs.tag_object }}", COMMON)
        self.assertIn("value: ${{ jobs.build.outputs.tag_object }}", COMMON)
        compare = RELEASE.split("  compare:", 1)[1]
        metadata = compare.split("      - name: Parse and validate inert tag metadata", 1)[1].split(
            "      - name:", 1
        )[0]
        self.assertIn("EXPECTED_TAG_OBJECT: ${{ needs.build.outputs.tag_object }}", metadata)
        self.assertIn('[[ "$tag_object" == "$EXPECTED_TAG_OBJECT" ]] || {', metadata)
        self.assertIn("RELEASE_TAG_OBJECT: ${{ needs.build.outputs.tag_object }}", compare)
        self.assertNotIn("steps.metadata.outputs.tag_object", compare)

    def test_artifacts_are_distinguished_and_retained_ninety_days(self):
        self.assertIn("rc-accepted-", RC)
        self.assertIn("rc-comparison-", RC)
        self.assertIn("name: unverified-${{ inputs.mode }}-build-", COMMON)
        self.assertIn("verified-release-candidate-", RELEASE)
        self.assertIn("release-comparison-", RELEASE)
        for source in (RC, RELEASE, COMMON):
            self.assertIn("retention-days: 90", source)

    def test_action_shas_are_pinned_and_node20_actions_removed(self):
        self.assertIn("actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09", RC + RELEASE + COMMON)
        self.assertIn("actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f", RC + RELEASE + COMMON)
        self.assertIn("actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131", RC + RELEASE + COMMON)
        self.assertNotIn("11d5960a326750d5838078e36cf38b85af677262", RC + RELEASE + COMMON)
        self.assertNotIn("ea165f8d65b6e75b540449e92b4886f43607fa02", RC + RELEASE + COMMON)
        integration = (WORKFLOWS / "issue10-11-integration.yml").read_text(encoding="utf-8")
        self.assertIn("actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09", integration)
        self.assertIn("persist-credentials: false", integration)

    def test_ruleset_stays_manual_and_docs_declare_mutable_runner(self):
        docs = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        self.assertIn("label and APT repositories remain mutable", docs)
        self.assertIn("actions: read", docs)
        self.assertIn("never\ncreates, edits, or publishes", docs)
        self.assertIn("Active Tag\nRuleset", docs)
        self.assertIn("COMPARISON.md", docs)

    def test_readme_documents_the_current_annotated_tag_path_without_tag_commands(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/release-workflow.md", readme)
        self.assertIn("annotated tag", readme)
        self.assertIn("90日", readme)
        self.assertIn("実機受入", readme)
        self.assertIn("製品責任者", readme)
        self.assertIn("dch", readme)
        self.assertNotIn("7日間", readme)
        self.assertNotIn("git tag", readme)
        self.assertNotIn('git push origin "v', readme)

    def test_no_unescaped_backticks_inside_double_quoted_shell_strings(self):
        # An unescaped backtick inside double quotes is a command substitution:
        # `.changes`/`.buildinfo` must never be evaluated by the shell.
        for path in sorted(WORKFLOWS.glob("*.yml")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                in_double = False
                escaped = False
                for char in line:
                    if escaped:
                        escaped = False
                        continue
                    if char == "\\":
                        escaped = True
                        continue
                    if char == '"':
                        in_double = not in_double
                        continue
                    if char == "`" and in_double:
                        self.fail(f"{path.name}:{number}: unescaped backtick inside double quotes: {line.strip()}")

    def test_final_decision_is_separate_from_the_comparison_verdict(self):
        for source, label in ((RELEASE, "Record the final pipeline decision"), (RC, "Record the final RC decision")):
            self.assertIn("scripts/release_pipeline.py finalize", source)
            self.assertIn("final-decision.json", source)
            self.assertIn(label, source)
            self.assertLess(source.index(label), source.index("path: comparison/") if "path: comparison/" in source else len(source))
            self.assertNotIn("append-hold", source)
        comparison_upload = RELEASE.index("name: release-comparison-")
        self.assertLess(RELEASE.index("Record the final pipeline decision"), comparison_upload)
        self.assertLess(RELEASE.index("Upload verified release candidate"), comparison_upload)
        rc_upload = RC.index("name: rc-comparison-")
        self.assertLess(RC.index("Record the final RC decision"), rc_upload)
        self.assertLess(RC.index("Upload verified RC bundle"), rc_upload)
        self.assertIn("--final-artifact-id", RELEASE)
        self.assertIn("--final-artifact-id", RC)
        self.assertIn("verified_candidate_upload=${{ steps.verified.outcome }}", RELEASE)
        self.assertIn("accepted_rc_upload=${{ steps.accepted.outcome }}", RC)
        self.assertIn("--evidence \"accepted_rc_manifest=accepted-rc/manifest.json\"", RELEASE)

    def test_rc_compare_job_confirms_dependency_results_and_artifact_ids(self):
        self.assertIn("scripts/release_pipeline.py requirements", RC)
        self.assertIn("rc-requirements.json", RC)
        self.assertIn('--github-output "$GITHUB_OUTPUT"', RC)
        self.assertIn("steps.requirements.outputs.ready == '1'", RC)
        self.assertIn('--artifact-id "build_a=$BUILD_A_ARTIFACT_ID"', RC)
        self.assertIn('echo "decision=$(jq -r \'.decision\' comparison/comparison.json)"', RC)
        self.assertNotIn('echo "decision=PASS"', RC)

    def test_annotated_tag_identity_is_recorded_with_object_and_commit(self):
        self.assertIn("scripts/release_pipeline.py tag-identity", RELEASE)
        self.assertIn('--tag-object "$tag_object"', RELEASE)
        self.assertIn("tag-identity.json", RELEASE)
        self.assertIn('--tag-identity "$RUNNER_TEMP/tag-identity.json"', RELEASE)
        self.assertIn('--expected-tag-object "${{ needs.build.outputs.tag_object }}"', RELEASE)
        self.assertIn("annotated_tag_object", (ROOT / "scripts" / "release_pipeline.py").read_text(encoding="utf-8"))
        docs = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        self.assertIn("annotated_tag_object", docs)
        self.assertIn("tag_target_commit", docs)
        self.assertIn("scripts/verify_release_safety.py", docs)
        self.assertIn("--expected-tag-object", docs)
        self.assertIn("not authoritative for what", docs)
        self.assertIn("artifact name is a label, not a verdict", docs)
        self.assertIn("final-decision.json", docs)
        self.assertIn("artifact service is unavailable", docs)
        self.assertIn("head_sha", docs)

    def test_hold_keeps_diagnostics_and_does_not_claim_verified_names_are_absent(self):
        # finalize exits non-zero on HOLD, so the following steps must still be unconditional.
        self.assertIn(
            "- name: Upload comparison, final decision, and diagnostic report\n        if: always()", RELEASE
        )
        self.assertIn(
            "- name: Upload comparison, final decision, and HOLD diagnostics\n        if: always()", RC
        )
        self.assertIn("A verified-release-candidate-named artifact is a label only", RELEASE)
        self.assertIn("An rc-accepted-named artifact is a label only", RC)
        self.assertNotIn("Only unverified tag build and diagnostic artifacts may exist", RELEASE)
        self.assertNotIn("Only unverified build artifacts and diagnostics exist", RC)

    def test_build_validates_the_changelog_date_and_exports_source_date_epoch(self):
        self.assertIn("scripts/release_pipeline.py changelog-date", COMMON)
        self.assertIn('echo "SOURCE_DATE_EPOCH=$source_date_epoch" >> "$GITHUB_ENV"', COMMON)
        self.assertIn('echo "PSC_CHANGELOG_DATE=$changelog_date" >> "$GITHUB_ENV"', COMMON)
        date_step = COMMON.index("scripts/release_pipeline.py changelog-date")
        build_step = COMMON.index("dpkg-buildpackage -us -uc")
        self.assertLess(date_step, build_step)
        docs = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        self.assertIn("SOURCE_DATE_EPOCH", docs)
        self.assertIn("in the future", docs)
        self.assertIn("kernel_release", docs)
        self.assertIn("environment_diagnostics_differences", docs)
        self.assertIn("HOLD regardless of the kernel value", docs)


if __name__ == "__main__":
    unittest.main()
