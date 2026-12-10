# Release promotion and rollback runbook

The v0.2.0 release remains blocked until the [production roadmap](../PRODUCTION_ROADMAP.md) acceptance criteria, exact-source CI gates, enforcing security scans and reference-release acceptance are satisfied. Live AWS/EKS and Snowflake certification are deferred for this explicit v0.2.0 reference release only. This runbook does not authorize spending, deployment or tag creation.

## Pre-promotion record

For the proposed commit, retain the maintainer approval, PR review, successful main workflow run IDs, test artifacts, scan reports, previous compatible source commit and four immutable application image references. Record the supporting infrastructure image references, migration ledger version, configuration revision (redacted), backup checksum and tested recovery objectives. Do not fabricate missing digest references or use latest tags.

For an existing v0.1.1 deployment, independently recover its actual deployed digest and configuration records. The historical source tag is known, but a complete verified four-image registry set for it has not been established. If rollback artifacts or schema compatibility cannot be verified, stop and prepare a tested recovery plan before upgrading.

## Promotion procedure

1. Confirm the clean approved main commit, completed roadmap items, latest successful exact-source runs and absence of unresolved HIGH/CRITICAL image findings. For v0.2.0 reference scope, explicitly record deferred live AWS/EKS and Snowflake certification; require separate evidence before enabling those deployments.
2. Review the candidate changelog and version-specific notes. Verify the target tag does not already exist. Only the maintainer may authorize creating and pushing a new annotated release tag.
3. Inspect the tag workflow. It must build, scan and transfer the four exact candidate images, validate their identities and run a no-rebuild integration smoke before any registry promotion. Verify the post-promotion smoke by registry digest before GitHub Release creation.
4. Download release evidence and verify the source archive checksum using sha256sum -c from the downloaded artifact directory (or the documented archive path). Verify all four service manifests, immutable registry digests, source commit, SBOMs, vulnerability inventories and release workflow evidence. Record the actual tag, asset URLs and verification timestamp.
5. In an authorized disposable staging environment, exercise the documented deployment, authenticated operations, private network checks, backup/restore and rollback on the approved configuration. Do not use production data for the rehearsal.

## Failure recovery

If an image or publication job fails, stop promotion and retain the candidate and registry evidence. Some version tags may already have been written because publishing four images is not atomic. Do not force-push a tag, replace a mismatched version image or advance moving aliases. Reconcile each existing version reference with the exact approved candidate image identity and digest; retry only with an identical verified candidate and successful prerequisite gates. If the source or candidate changes, use a new reviewed version instead of rewriting history.

If staging or deployment fails, stop traffic promotion and pause new writes where the approved recovery plan requires it. Restore the previous known-good configuration and immutable images, use the documented atomic Helm rollback where applicable, and verify readiness, authenticated persistence, metrics, isolation and operator-visible recovery. Never assume application rollback reverses migrations. If backward compatibility is absent, use a separately authorized isolated database restore and reconciliation plan, not an overwrite of a live warehouse. Record elapsed recovery time, lost/reconciled data and incident follow-up.

## Release acceptance record

Populate before declaring the release complete:

- Tag, exact source commit, release URL and approval:
- Exact-source workflow IDs/attempts and source archive checksum:
- Ingestion, drift, Guard and dashboard immutable digest references:
- Per-image SBOM, enforcing vulnerability report and image-ID verification:
- Candidate and registry digest smoke run IDs:
- Prior compatible source/configuration/image set and tested rollback evidence:
- Migration ledger version, backup checksum, restore verification and recovery objectives:
- Cloud certification status: deferred/unverified for v0.2.0 reference publication; actual AWS account acceptance and workload identity/delivery/cleanup evidence required before live deployment:
- Known limitations, environment scope and owner sign-off:

Empty fields do not count as passing evidence. Reference CI is not a production certification. The release has not yet been published.

## Offline release evidence verification

The release workflow now validates the assembled evidence before creating the GitHub Release. To repeat the check, place the source archive, its checksum and release-gates.json in a directory, and place the twelve service manifest/scan/SBOM files in its image-evidence subdirectory (GitHub Release assets are flat, so reconstruct that layout). From the matching reviewed source checkout run:

```bash
python3 -m scripts.verify_release_bundle ./downloaded-release --tag v0.2.0 --commit "$APPROVED_SOURCE_SHA" --repository CoreyLeath-code/SentinelAI
```

The verifier requires the exact expected repository, commit, eleven successful workflow records, versioned registry names, immutable digests, scan/SBOM checksums, valid CycloneDX inventory and zero unresolved HIGH/CRITICAL findings. The archive checksum uses a portable basename. This detects missing, inconsistent or corrupted evidence; it is not an independent signature or registry verification. Obtain trusted release evidence and separately verify the registry digests and deployment rollback. The tag-only verification path has not yet executed; ordinary CI tests use synthetic bundles.

## Bundled release preflight

The readiness checker reports every incomplete Phase 1–6 checklist item and any missing minimum checklist entries in one invocation. The exact-source workflow checker also reports all failed or unavailable required workflows in one invocation, retaining its fail-closed behavior and never writing success evidence when any gate fails. Run these against the reviewed source before creating a release tag. Security scans remain mandatory. Independently verified cloud evidence is mandatory for live cloud certification, not for the explicitly scoped v0.2.0 reference publication.

### Exact source archive verification

The release bundle verifier now additionally regenerates the Git tar archive for the approved commit and expected release prefix, compares the decompressed archive length and SHA-256, and rejects truncated or extra content. The CLI requires access to the reviewed Git commit (use `--source-checkout` if the checkout is elsewhere). A matching compressed-file checksum alone is not sufficient. Use a trusted local clone and reviewed commit; this is not a digital signature or independent provenance attestation.

## Final pre-tag review

From a clean approved checkout with authenticated read-only GitHub CLI access, run `python3 -m scripts.review_final_acceptance --repository CoreyLeath-code/SentinelAI --commit APPROVED_SHA --tag v0.2.0 --reference-only`. This command never creates tags, writes credentials, deploys resources or authorizes a release. It reports roadmap and exact-source workflow blockers, clean checkout and local tag status, version notes, and disposable delivery evidence consistency. Older delivery evidence is accepted for consistency review only when its tested commit is an ancestor and all tracked Terraform file hashes match the proposed commit; independently review changes to the harness and cloud assumptions. For the reference-only scope, verify the committed maintainer scope decision, exact-source security scans, remote tag absence, rollback limitations and explicit maintainer authorization before promotion. Without the explicit reference-only flag, the default preflight continues to require live delivery evidence; actual live deployment also requires separate EKS workload identity and connectivity validation. A zero exit means automated checks found no blockers, not that manual review or release authorization is complete.

## Mandatory clean release candidates

Following the verified zero-HIGH/CRITICAL results in PR #188, the candidate build and transfer scripts enforce the same vulnerability policy unconditionally, including PR checks. The previous `RELEASE_ENFORCE` environment switch no longer changes the decision. A regression test uses synthetic checksummed archives and a stub Docker command to prove that HIGH and CRITICAL findings prevent image loading, while clean evidence proceeds. Tag publication continues to require all exact-source and roadmap gates. The PR #188 smoke does not prove GHCR publication, actual EKS identity or live cloud delivery. Stop at the remaining acceptance requirements rather than treating CI as authorization.
