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

## UI-002 — Model Hub

From the repository root, create an independent SDK environment (do not
install into Hunyuan or Paint3D):

    python3 -m venv apps/studio/.model-hub-venv
    apps/studio/.model-hub-venv/bin/python -m pip install -r apps/studio/model-hub-requirements.txt
    python3 -m unittest discover -s tests -p test_studio_model_hub.py -v
    cd apps/studio
    npm run build
    cargo check --manifest-path src-tauri/Cargo.toml
    npm run tauri -- dev

Select **Model Hub** from the sidebar. Pipeline models probes the existing
default configuration and local files without loading models. Discover searches
Hugging Face public metadata or accepts an exact owner/model repository ID.
Inspect shows declared license, gated status, commit revision and supported
file sizes. Select one file and explicitly confirm before downloading.
Downloads use the normal Hugging Face cache, reuse cached files and pin the
inspected commit. Gated access requires the user to accept terms on Hugging
Face and authenticate via the SDK's normal local login/token mechanism.
Do not enter API secrets in Studio. No third-party model code is executed.

My models registers existing nonempty GGUF/safetensors files or an
OpenAI-compatible server URL and model identifier. Assignments stores
role-specific preferences in outputs/.studio/model_hub.json (ignored by Git).
Downloaded files need an explicit declared capability before assignment.
Server profiles are saved only; endpoints are not contacted. File existence,
declared role and a Hub license tag are not proof of compatibility or licensing
for a particular use. No pipeline config is overwritten. Installed weights,
projector, model config and compatible runtime must be evaluated together.

For this milestone downloads are serialized and display a running state,
not byte progress or cancellation. Downloading one file does not install a
complete inference backend. Multi-file recipe installation, user-defined cache
location, complete model validation, live inference, credential storage,
runtime scheduling and execution bindings for assignments are later milestones.
The SDK and Rust/TypeScript builds require local verification.
