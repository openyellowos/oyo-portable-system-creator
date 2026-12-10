# Debian release-candidate and tag workflow

This document describes the artifact-only release process. GitHub Actions never
creates, edits, or publishes a tag or GitHub Release. Public release remains a
separate administrator action after an explicit product-owner approval.

## Shared build and version identity

`build-rc.yml` and `build-release.yml` are thin callers of
`.github/workflows/release-build.yml` (`workflow_call`). The shared workflow owns
checkout, dependency installation, test and compile gates, `dpkg-buildpackage`,
asset validation, and manifest generation. Its runner is `ubuntu-24.04`; callers
cannot override the runner or build steps. All Actions are pinned to full commit
SHAs and checkout uses `persist-credentials: false`.

The source version comes from the first entry in `debian/changelog`, parsed by
`dpkg-parsechangelog` and checked against the existing stable `vMAJOR.MINOR.PATCH`
policy. The gate still requires package name `oyo-portable-system-creator`,
native source format `3.0 (native)`, a non-`UNRELEASED` distribution, and
matching Debian artifact identity. Workflow names, artifact names, summaries,
manifests, and tag arguments do not contain a release-version literal.

Before an RC build, the workflow reads all existing version tags and GitHub
Releases. API errors or an incomplete response stop the workflow. A pre-tag RC
fails if that version already has a Git tag or Release. A formal tag build uses a
separate check: the exact current `v<version>` tag is allowed, but a published
Release or duplicate tag is not. The live tag ref must retain the same annotated
tag-object SHA (not merely peel to the same commit) before testing, before the
unverified artifact is staged, and before a candidate is verified.

## Environment manifest and scope of reproducibility

`environment.json` records the runner label, actual hosted-image OS/version,
`/etc/os-release`, kernel, architecture, the common workflow file SHA-256, and
installed versions of `build-essential`, `devscripts`, `debhelper`, `dpkg-dev`,
`dpkg`, `dh-python`, `gcc`, `make`, `python3`, `python3-pyqt6`, and `rsync`. The
manifest separately records commit, workflow reference/source SHA, run ID,
attempt, and UTC build time. The normalized comparable subset is JSON-serialized
with sorted keys and hashed into `fingerprint_sha256`; execution IDs and time are
excluded from the fingerprint.

The execution record is written under `$RUNNER_TEMP`, outside the source tree,
and copied into the bundle only after `dpkg-buildpackage` completes. This keeps
per-run timestamps and IDs out of the native source archive. The shared workflow
also requires the executing workflow source SHA to equal the checked-out commit;
if a `workflow_dispatch` selects a different source ref from the revision that
supplied the caller/reusable workflow, the build stops with HOLD.

The `ubuntu-24.04` label and APT repositories remain mutable. This change does
**not** pin a container digest, APT snapshot, or every transitive package, and
does not claim a permanently identical build environment. It detects observed
runner/toolchain drift: missing environment data or differing fingerprints
cause HOLD. The RC gate independently runs two clean jobs from the same resolved
full commit SHA; it requires equal environment fingerprints, `.deb` hashes, and
source `.dsc`/`.tar.xz` hashes. This pre-tag test does not guarantee that a later
tag workflow will see the same runner image; the post-tag comparison checks the
actual tag-build environment again.

## RC build and hardware acceptance

1. Run `Build and compare release candidate` using `workflow_dispatch`, with
   `main` or the intended full commit/ref. The caller resolves the reference
   once and passes that immutable SHA to two separate reusable-workflow jobs.
   This avoids branch movement or reuse of build output between the two jobs.
2. Both jobs install the same dependencies, run
   `scripts/run_release_tests.py` (zero tests or skips fail), compile Python,
   build packages, validate them, and upload uniquely named
   `unverified-rc-build-*` artifacts. Each build records its actual checked-out
   commit in its manifest. The workflow-dispatch run's `head_sha` may differ
   from the selected ref; the selected SHA is resolved and checked out explicitly
   and the manifest is authoritative for the build's source commit. The caller
   workflow source SHA must also match that selected commit; otherwise the job
   stops rather than recording a fingerprint for a different workflow revision.
3. The compare job downloads both artifacts by their distinct artifact IDs. It
   compares package, version, commit, architecture, environment fingerprint,
   `.deb` bytes and source archive bytes. A failed comparison or unavailable
   artifact is HOLD; it uploads diagnostics but does not upload an accepted RC.
4. On success, it uploads a separately named `rc-accepted-*` artifact and a
   `rc-attestation.json` recording the two build artifact IDs, manifest hashes,
   `.deb` hashes, environment fingerprint, run ID/attempt, and comparison hash.
   The accepted artifact also contains the comparison reports. The summary shows
   the accepted artifact ID, manifest SHA-256, and `.deb` SHA-256. The underlying
   build artifacts and accepted artifact are retained for 90 days.
5. TOSHIO performs hardware acceptance on the accepted RC. Before creating a
   tag, the operator independently records that the exact RC's commit, package
   version, architecture, `.deb` SHA-256, and artifact ID match the acceptance
   record, and confirms the accepted artifact is still downloadable. A green
   software build/comparison is not hardware acceptance.
6. Independently review the change and tests, and obtain explicit product-owner
   approval to create the annotated tag. Neither Actions nor this document
   creates that approval.

### Annotated tag metadata format

Future formal tags must be annotated tags. Add exactly one metadata block at the
end of the tag message (the JSON is data, never shell code):

```text
PSC-Release-Metadata:
{
  "schema": 1,
  "version": "<package version>",
  "commit": "<full lowercase commit SHA>",
  "run_id": 123456789,
  "run_attempt": 1,
  "artifact_id": 987654321,
  "manifest_sha256": "<64 lowercase hex characters>",
  "deb_sha256": "<64 lowercase hex characters>"
}
```

Metadata does not contain the artifact ID inside the manifest: the artifact ID
only exists after upload. The operator copies the ID and hashes from the
successful RC run summary. The manifest is sealed before upload; metadata then
points to that manifest and uploaded artifact without a circular dependency.
The tag message is not a signed attestation or proof of authorization.
The live tag must continue to reference the exact annotated tag object whose
message was parsed; replacing that annotation or changing to a lightweight tag
is HOLD even if the replacement peels to the same commit.

## Formal tag build and post-tag comparison

After the approved annotated tag is created, `build-release.yml`:

1. Checks out the immutable event SHA, requires the tag object to be annotated,
   matches tag/changelog version and tag target/checkout SHA, parses the metadata
   as strict JSON (rejecting missing, duplicate, extra, malformed, or unsafe
   values), checks version collisions, and verifies the live tag target.
2. Uses the same shared build workflow on `ubuntu-24.04` and records a candidate
   artifact named `unverified-tag-build-*`. This artifact is not release-approved.
3. In the separate comparison job, uses `actions: read` only to read the
   selected run and exact artifact ID from the same repository. The API checks
   that the run is the successful `build-rc.yml` `workflow_dispatch` run with
   the specified attempt, that the artifact belongs to that run and attempt,
   and that it is not expired. Since the dispatch input ref can differ from the
   run's `head_sha`, the workflow does not confuse those values: it checks the
   actual checked-out commit in the sealed manifest, the selected run/attempt,
   and the artifact's run association/name. It downloads the exact artifact by
   ID; it never substitutes a newer or “latest” RC.
4. Verifies the downloaded artifact archive size, manifest SHA-256, manifest
   asset sizes/checksums, environment record, RC attestation and its two
   independent build artifact IDs. It fetches those exact two build artifacts,
   checks their run/attempt associations, manifests, hashes and availability,
   and repeats the two-build comparison. Missing, expired, inaccessible,
   modified, or mismatched evidence is HOLD.
5. Compares the selected accepted RC against the tag build for commit, package,
   version, architecture, environment fingerprint, `.deb` SHA-256 and size,
   `.dsc`/source-tar checksums, `.changes` and `.buildinfo` checksums, plus every
   artifact's size and hash as recorded in each manifest.

The `.deb` must be byte-for-byte identical for the normal verified-candidate
path. The `.dsc` and native source tarball must also be byte-identical. The
`Source`, `Version`, `Architecture`, and (for `.changes`) `Distribution` fields
in `.changes`/`.buildinfo` are required and must match. Their complete bytes may
vary for build-date/path/environment records; those differences and unified
metadata diffs are retained for human analysis, not automatically declared
harmless. Environment fingerprints must still match. Any missing identity
field or identity mismatch is HOLD.

On PASS, the workflow creates a separately named
`verified-release-candidate-*` Actions artifact containing the tag-built
candidate, manifest, and post-tag comparison. It does **not** create a GitHub
Release or publish anything. On mismatch or verification failure, it uploads a
`release-comparison-*` diagnostic artifact and leaves only clearly named
unverified candidates; it never uploads a verified candidate.

## HOLD conditions and diagnostics

HOLD if any required API/read fails; environment data is absent; environment
fingerprints differ; an RC run/artifact is unsuccessful, expired, unavailable,
from another repository/workflow/attempt, or does not identify the actual
checkout; metadata is malformed/duplicated/incomplete; a manifest or artifact
hash/size differs; identity fields differ; the `.deb` or required source bytes
differ; or the live tag changed. No warning-only continuation or automatic
exception path exists.

The comparison artifact contains JSON and Markdown summaries with compared
SHA-256 values, environment field differences, HOLD reasons, `.deb` package
file paths/hashes, bounded unified text diffs for maintainer scripts and package
metadata, and `.changes`/`.buildinfo` identity and text differences. The tool
extracts package files for comparison only; it does not execute maintainer
scripts. Diagnostic artifact upload runs after failed comparison steps.

For an exception, keep the automated status HOLD. An independent reviewer must
examine the exact diff and evidence, require additional tests where appropriate,
and the product owner must explicitly approve the exception in writing. Record
the review, test evidence, approval, rationale, and residual risk in the release
record. No workflow input or bypass option can mark a HOLD as verified.

## Artifact retention and durable records

GitHub Actions artifacts are configured for 90-day retention. This is not
indefinite retention; it may be shorter than the release cycle. Before the
artifact's expiration, an authorized operator must download and securely
archive the accepted RC bundle, its two independent build bundles, manifests,
environment records, attestation, and comparison reports in the project's
controlled release record/storage, then record each artifact ID, run/attempt,
archive location, archive file size, and archive SHA-256. Verify the archive by
re-reading it before relying on it. The tag workflow still requires GitHub's
exact artifact ID to be available; a local copy does not silently substitute
for a missing API artifact. If the selected artifact expires or cannot be
downloaded, HOLD and prepare/approve a new RC explicitly—never auto-select a
different run. No draft Release is used as storage.

## Administrator publication gate

Before manually creating or publishing a Release, an authorized administrator
must inspect the `verified-release-candidate-*` artifact and comparison report,
re-resolve the live tag to the exact build commit, and confirm an Active Tag
Ruleset covers `refs/tags/v*` with update/deletion restrictions and no bypass
actors. Reconfirm these settings immediately before publication. The Actions
workflows have no `contents: write` or Release mutation path. The separate tag
comparison job has `actions: read` only because it must retrieve the exact
cross-run RC and its two build artifacts by ID; build jobs do not receive that
permission. The administrator must also obtain explicit product-owner approval
to publish. If any check or approval is unavailable, do not publish.

GitHub does not offer an atomic “publish only if this tag still points to SHA X”
operation. Manual publication, Ruleset state, and privileged administrators
remain operational trust boundaries.

## Node.js 20 warning and Action pins

The previous workflows pinned checkout SHA
`11d5960a326750d5838078e36cf38b85af677262` and upload-artifact SHA
`ea165f8d65b6e75b540449e92b4886f43607fa02`; their action metadata declared
Node.js 20, matching the deprecation warning seen in the merge CI. This change
uses:

- `actions/checkout` v5.1.0, SHA
  `fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09` (`node24`);
- `actions/upload-artifact` v6.0.0, SHA
  `b7c566a772e6b6bfb58ed0dc250532a479d7789f` (`node24`);
- `actions/download-artifact` v7.0.0, SHA
  `37930b1c2abaa49bbe596cd826c3c89aef350131` (`node24`).

Checkout and upload pins are updated only where used by these release workflows
and the existing offline-test workflow. The download action is required for
exact artifact-ID retrieval. These versions require a runner supporting Node
24 (GitHub-hosted `ubuntu-24.04` is used); no unrelated Actions or workflow
permissions were updated. Sources: [checkout v5.1.0](https://github.com/actions/checkout/releases/tag/v5.1.0),
[upload-artifact v6.0.0](https://github.com/actions/upload-artifact/releases/tag/v6.0.0),
[download-artifact v7.0.0](https://github.com/actions/download-artifact/releases/tag/v7.0.0).

## Historical v1.0.0 comparison record

Issue #47 refers to `releases/v1.0.0/COMPARISON.md`. It was not present in the
reviewed `main` tree, the `v1.0.0` tag, or the GitHub Release assets; this was
confirmed during the read-only investigation. Do not infer or reconstruct that
missing file. For the historical incident, use the original workflow runs and
the v1.0.0 acceptance/release records as the surviving references: RC runs
[`48060708730`](https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/48060708730)
and [`47819920945`](https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/47819920945),
formal tag run
[`48062540077`](https://github.com/openyellowos/oyo-portable-system-creator/actions/runs/48062540077),
[acceptance record](acceptance-record-v1.0.0.md), and
[release notes](release-notes-v1.0.0.md). They document the detected runner and
`dh-python` drift and resulting `.deb` differences. The original v1.0.0 tag,
release, and published artifacts remain unchanged.
