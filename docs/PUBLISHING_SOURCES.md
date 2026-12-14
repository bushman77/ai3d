# Publishing Sources (PS-001)

A publishing source is a stable named destination for compiled game content, not a local authoring project. Studio is the eventual publisher; a game launcher is a separate consumer.

## Configure a source

1. Confirm Git and Git LFS are detected under Settings > Dependencies (managed installations and custom executable overrides are supported).
2. Open **Publishing Sources** in the workspace sidebar and choose **New source**.
3. Enter a unique ID (for example, `spacenova-production`), a display name, the HTTPS URL of an existing GitHub repository, and the branch (for example, `main`).
4. Save the source. Select **Test connection**. A successful test reports Git and Git LFS versions plus the requested branch's current commit.
5. Expand **Source descriptor for a consuming application** to copy its JSON.

The destination must already exist and have the requested branch. Studio does not create the repository, alter its visibility, authenticate interactively, or change remote files. A readable branch is not evidence of write authorization or working LFS transfers. Use Git's configured credential helper for private repositories. Do not embed tokens in URLs.

Source configuration persists in the platform app configuration directory in `publishing_sources.json`, independently of the current AI3D workspace. Source IDs are immutable; deleting a source removes only the local registration.

## Descriptor contract

```json
{
  "id": "spacenova-production",
  "name": "SpaceNova Production",
  "provider": "git-lfs",
  "repository": "https://github.com/OWNER/REPOSITORY.git",
  "branch": "main",
  "catalog": "catalog.json"
}
```

The provider and catalog location are fixed for this first rendition. The descriptor has no credentials. This is a destination registration, not a published or signed content catalog.

## Next milestones

- PS-002: confirm authenticated write and actual LFS connectivity in a disposable test source.
- PS-003: publish an explicitly selected, redistribution-authorized export via Git LFS.
- PS-004: update the source catalog with immutable asset identity, revision, byte length, full SHA-256 and repository path.
- PS-005: independently fetch a published revision and verify its bytes.
- PS-006: publish another revision without overwriting the first.

No SpaceNova changes are part of this milestone. Do not upload third-party or extracted game assets without permission to redistribute them.

## Test

Run `python3 scripts/ai3d-build.py test` from the AI3D checkout. Native unit tests cover descriptor validation, persistence and duplicate IDs. The remote branch probe is manually tested in Studio using a real configured source.
