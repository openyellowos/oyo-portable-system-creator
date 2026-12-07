# Debian release-candidate workflow

The tag-triggered GitHub Actions workflow is fail-closed through candidate
validation. It resolves the pushed lightweight or annotated tag to a full
commit SHA, checks out and tests that exact commit, runs Python compilation,
builds the Debian source and binary packages, and validates the tag/changelog/
package versions, distribution, required files, and embedded SHA-256 lists.
It reads the live GitHub tag ref before tests/build and again before uploading
the candidate. A missing ref, API failure, unsupported Git object, or SHA
mismatch fails the run. Build and test jobs have only `contents: read`.

## Publication is intentionally manual

The workflow uploads a validated Actions artifact with a seven-day retention
period and writes the expected tag and build commit to the job summary. It does
**not** create a GitHub Release (including a Draft), upload Release assets, or
publish a Release. There is no Actions job or API path that can make a Release
public. This is the fail-safe fallback because the workflow cannot reliably
prove the absence of Ruleset bypass actors using its least-privilege token.

Before manually creating or publishing a Release, an administrator must:

1. Download the artifact from the exact successful tag workflow run and inspect
   its manifest and files. Confirm the tag, package version, source commit, and
   SHA-256 values match the intended release.
2. Re-resolve the current remote tag and confirm it still points to the build
   commit recorded in the manifest and workflow summary.
3. In GitHub settings, confirm an **Active** Tag Ruleset covers
   `refs/tags/v*`, has no exclusions that leave release tags unprotected,
   restricts both updates and deletions, and has no bypass actors.
4. If any information is absent, inaccessible, or inconsistent, do not create
   or publish the Release. Keep the release on HOLD and request an authorized
   administrator to investigate.

GitHub does not provide an atomic “publish this Release only if this tag still
resolves to SHA X” operation. The workflow's tag checks can detect changes that
occur before each check, but cannot lock the remote ref afterward. Because the
workflow no longer creates or publishes a Release, a tag movement after the
last check cannot cause an automated public release. For a future manual
publication, the Active Ruleset is the protection against updates/deletions
during the administrator's final check and publication interval. Privileged
administrators may still change/remove governance or bypass it; this remains a
GitHub settings and operational trust boundary.

## Ruleset API and permission findings

GitHub's REST documentation says `GET /repos/{owner}/{repo}/rulesets/{id}` can
use a fine-grained token with repository `Metadata: read`, but the
`bypass_actors` property is only returned to a requester with write access to
that Ruleset. The organization Ruleset GET endpoint requires organization
`Administration: write` for a fine-grained token and has the same write-access
condition for returning bypass actors. Those permissions are not appropriate
for an automatic release workflow, so no elevated audit token or secret is
used. See the [repository Ruleset endpoint](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)
and [organization Ruleset endpoint](https://docs.github.com/en/rest/orgs/rules#get-an-organization-repository-ruleset).

The GraphQL schema exposes Rulesets, bypass-actor connections, and a
`totalCount` field, but the published schema does not specify the authorization
or redaction guarantees needed to interpret a count of zero for the exact
Actions token. A read-only request against another public repository returned
a count while redacting actor nodes, but that is an observation, not a
guarantee for this repository or token. Therefore GraphQL is not used as a
publication gate. See the [GraphQL repository schema](https://docs.github.com/en/graphql/reference/repos).

As of 2026-12-06, the repository has an Active Tag Ruleset
`protect-release-tags` (ID 28660228) targeting `refs/tags/v*`, with update,
deletion, and non-fast-forward restrictions, no exclusions, and an empty
bypass list confirmed in the administrator UI. Reconfirm these settings
immediately before publication. This workflow does not create, change, or
audit GitHub Rulesets, secrets, tags, or Releases.

## Tests and release limitations

The workflow runs the offline release suite before compiling/building. The
test runner treats failures, skips, and zero discovered tests as failure, and
installs `rsync` so the existing rsync-backed test is not silently skipped.
USB and block-device operations are excluded.

This workflow validates candidate artifacts locally and stores them as an
Actions artifact; it does not verify Release-hosted asset upload digests since
it does not upload Release assets. Manual Release creation/publication, exact
Actions-token visibility of Rulesets, and the final operator procedure must be
verified separately before a public release. This change does not update the
Debian changelog, configure a Ruleset, or authorize any release.
