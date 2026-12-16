# Project publishing settings (PM-002)

Open Projects, select a game project, then select Publishing. Select Local directory or GitHub Releases (or Not configured to clear). Set an absolute local directory, using the folder chooser or a typed path. For GitHub Releases, enter a plain HTTPS GitHub repository URL, without credentials or release paths. The local directory is a future export destination or release staging directory. For SpaceNova, a possible release repository is https://github.com/bushman77/SpaceNova-assets; it is not created by this milestone.

The optional publishing object lives in that project's project.json. Older manifests without it continue to load. Settings changes are scoped to the active project and use existing atomic metadata persistence. Saving never creates the staging directory, packages files, creates a repository, probes the network, uploads files or stores credentials. The separate PS-001 Git LFS source registry remains unchanged; it is not used for these project destinations. Production content manifests, release tags, authentication and launcher integration are later work. No changes to the game server are required for this configuration increment.

Tests: project_manager::tests covers persistence, project isolation, clearing, legacy defaults and path/URL validation. Run cargo test --manifest-path apps/studio/src-tauri/Cargo.toml project_manager::tests and npm --prefix apps/studio run typecheck. In Studio, reopen a configured project and restart the application to verify the settings are retained.

## PM-003: first local release packaging profile

The command-line staging helper is an explicit SpaceNova content-v1 profile, not a generic restriction on AI3D asset formats. It reads the selected project's saved destination, stages a new immutable tag directory, and produces manifest.json plus flat digest-named release attachments (world-<sha256>.eqg and equipment-<sha256>.glb). These filenames are a proposed GitHub Releases transport convention; the existing launcher must be updated to consume them directly. The JSON descriptor matches the existing SpaceNova v1 client contract. One world is mandatory, and up to 127 equipment files can be selected. The tool checks byte counts, SHA-256, GLB headers and limits; it does not commission worlds, fully validate geometry, or certify licenses. The server's collision file is not a client release attachment. Select only the exact commissioned, authorized revisions. No source files are modified and no network or upload occurs. Run with Python 3.11 or newer.

```sh
python3 -m unittest discover -s tests -p test_stage_content_release.py
python3 scripts/stage-content-release.py --project projects/spacenova/project.json --tag content-v0.1.0 --world /absolute/path/to/continental_gateway.eqg --equipment /absolute/path/to/equipment.glb --confirm-rights
```

Omit --equipment for world-only staging if the game server requires no equipment assets. Only use --confirm-rights after reviewing all selected assets' redistribution rights. Verify the manifest against the server's required digests before uploading; this increment does not implement a Studio button, public upload, release activation or launcher integration.
