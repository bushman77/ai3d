# AI3D Studio — UI-001

Local Tauri 2 desktop shell with a TypeScript/Vite interface. This branch
inherits the character, architecture and EQEmulator pipelines without
relocating or modifying their processing implementations.

## Linux development

Use Node 22 LTS or newer, npm, a working Rust toolchain and the Tauri 2
system prerequisites:
https://v2.tauri.app/start/prerequisites/

On Ubuntu/Pop!_OS, install missing development packages as needed:

    sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file \
      libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev

From the repository:

    cd apps/studio
    npm install
    npm run build
    cargo test --manifest-path src-tauri/Cargo.toml
    npm run tauri -- dev

The Vite server binds to loopback on port 1420. The generated development
icons, node_modules, dist and Cargo build outputs are ignored. Dependency
lockfiles are not yet established; retain and review the ones generated
by the first successful installation before reproducible distribution.

## What works in this milestone

- Persistent dark application shell and navigation.
- Detect the current AI3D checkout (or choose its absolute directory in Settings).
- Read-only discovery under outputs/: character stages, architectural kits,
  buildings, families, settlement layouts and game packs, world-page libraries
  and EQG archives. The latest recognized character artifact represents each run.
- World libraries require the current world-preview index schema and page/mesh
  directories. Discovery does not validate all geometry or prove completeness.
- Project filtering, local evidence/path display and recent selection persistence.
- Runtime path detection for Python, Blender, NVIDIA utilities, AI backends,
  .NET, Wine and the native EQG writer. A path found is not a version,
  executable-health, model-weight or GPU compatibility test.
- A real WebGL2 context availability check (not the terrain renderer or benchmark).

Settings are stored in Tauri's per-user application config directory. The
existing output directories remain unchanged. Scans are shallow and bounded,
and do not follow directory symlinks during enumeration. No arbitrary shell
execution, asset redistribution, network import or automatic pipeline job launch.

## Current boundaries

The app is a development scaffold, not a release. New project creation,
arbitrary external project registration, project thumbnails, job execution,
full runtime configuration, shared WebGL terrain rendering and export controls
are upcoming integration tasks. Existing CLI commands remain available.
Linux native build and browser interaction need local verification.
Installer packaging is disabled until runtime compatibility is established.

## Acceptance

1. Start from the existing checkout and verify that the local project cards
   reflect actual outputs rather than synthetic example projects.
2. Switch workspaces, filter projects, select a project, restart and check that
   the selected project is prioritized in Recent projects.
3. Change the checkout path in Settings, scan, restart and check persistence.
4. Inspect Runtime manager and compare detected paths with the installed tools.
5. Record the WebGL2 context result. Do not infer rendering performance from it.
6. Run the Rust discovery regression test and existing pipeline tests before
   considering a merge to main.

Next: connect the existing WebGL terrain viewer and world manifests through
a constrained project adapter, then add the runtime configuration and job
controller before enabling processing buttons.
