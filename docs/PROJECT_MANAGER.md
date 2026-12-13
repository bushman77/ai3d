# PM-001 — Project Manager

## Goal

A game project is an explicitly created organizational container, not a discovered character, architecture kit, world or export. SpaceNova is a potential first project, not a hardcoded default. The project manager is independent of publishing.

## Current implementation

- Projects lists only registered game projects; Home shows the active project and links to workspace-wide tools.
- Create a project with a stable lowercase slug and display name. Default storage is `<workspace>/projects/<id>/project.json`; choose another existing parent directory with the native folder picker. The directory must not already exist.
- The local workspace registry is `<workspace>/.ai3d-projects.json` (schema `ai3d.project_registry.v1`). It records canonical project directories and active ID; each project owns a `project.json` (schema `ai3d.project.v1`) containing its name, stable ID and explicit output references.
- Open/close persists selection, rename only changes display name. Assign existing outputs from Unassigned assets to the active project; references use workspace-relative paths under outputs/. An output belongs to at most one project in this milestone. Unassign removes metadata only. Original assets remain intact.
- Missing output references remain visible and can be unassigned. Registry or manifest errors are surfaced rather than replaced with empty data. No project deletion, external project registration, automatic output migration, publishing, or background upload.
- Bounded JSON, atomic metadata writes, native validation of IDs/paths, exclusive new folder creation and exact discovered-output checks protect existing data. Keep the registry and external project manifests backed up; default project data is ignored by Git. Moving the workspace or custom project folders requires future relocation support.

## Transition boundaries

Existing character, architecture, world, asset-library and export workflows continue using the current workspace-wide directories and processors. Project cards and assigned outputs are separate. The active project is displayed globally but does not yet scope these processing tools or make newly generated outputs automatically belong to the project. Imported reusable kits, job routing, project-local source storage, revision lifecycle, publishing source associations and publishing remain later milestones.

Do not move or delete the current outputs to make this milestone work. Do not hardcode SpaceNova assets or infer ownership from filenames.

## Acceptance

1. Run `python3 scripts/ai3d-build.py test` and build/install the Linux desktop from the development branch.
2. Open Projects: the 31 existing discovered outputs (or current inventory) should be under Unassigned assets, with no game projects on a fresh registry.
3. Create SpaceNova (ID `spacenova`) and choose default or custom storage. Confirm project.json exists.
4. Assign the desired existing Earth or character output, verify it appears in the project under its category and disappears from Unassigned assets.
5. Restart Studio; confirm the active project persists. Rename and unassign a reference; confirm the original files remain unchanged.
6. Verify two projects cannot both own the same output, an existing directory is not overwritten, and invalid/corrupt metadata reports errors. Confirm missing files are reported instead of silently removing references.
7. Verify existing generation and world viewers still open through their established paths.

Native Rust tests cover creation, persistence, rename, selection, exclusive assignment, non-destructive unassignment, path validation and corrupt metadata. Local test/build and desktop acceptance remain pending. No production or asset publication changes.
