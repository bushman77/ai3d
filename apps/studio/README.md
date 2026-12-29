# AI3D Studio — development guide and milestone history

[Back to AI3D](../../README.md)

The sections below record the development milestones in order. Earlier descriptions of missing capabilities and pending installer work are historical; later milestones supersede them. For the current feature overview, installer instructions and limitations, start with the root README.

## PM-001 — Project Manager (current)

The Projects screen now manages registered game projects, not arbitrary outputs. Create a project, select its storage parent, open it, rename it, assign existing outputs and unassign references without deleting files. Active selection persists per workspace. See [Project Manager](../../docs/PROJECT_MANAGER.md) for the storage contract and verification steps. The earlier sections below are milestone history. Creation tools still use the existing workspace output paths.

## UI-001 — Initial desktop shell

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
Downloads use the AI3D workspace models directory by default, reuse cached files and pin the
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

## UI-003 — System intelligence, first integration

Settings now has General, Hardware, Performance and Storage sections.
Open Hardware or Storage to collect a snapshot; Refresh hardware repeats
the read-only probes. No model is loaded by hardware discovery.

- Common system RAM, available RAM, swap, CPU, OS and mounted filesystem
  capacity use sysinfo. These are snapshots, not reserved resources.
- Linux GPU identity comes from PCI sysfs; pciutils/lspci supplies optional
  descriptive names. NVIDIA memory and driver data are joined by PCI address
  using nvidia-smi. AMD VRAM-region values use kernel sysfs where exposed.
  Linux block device inventory uses lsblk (util-linux).
- Windows GPU identity and dedicated/shared memory use DXGI; CIM supplies
  driver versions where PCI vendor/device matching is unambiguous, and
  physical disk information. nvidia-smi may enrich unambiguous NVIDIA
  adapters. DXGI shared memory is not dedicated VRAM. Windows DXGI LUIDs
  are snapshot identifiers, not permanent hardware identities.
- Drive manufacturer/model/interface are reported as supplied by the OS.
  Virtual disks may appear; unknown values stay unknown. Physical device
  capacities are separate from mounted filesystem free capacity.
- CUDA, ROCm/HIP, Vulkan, SYCL and CPU inference capability are explicitly
  untested. Manufacturer identity alone does not prove support.
- Existing app settings migrate with default resource preferences. RAM/VRAM
  budgets and CPU offloading are saved planning preferences, not scheduler
  enforcement. The default minimum free-space reserve is 2 GiB.
- New Model Hub downloads check free space on the actual Hugging Face cache
  filesystem, with a full-file estimate plus configured reserve. Exact cached
  files can be reused without a fresh space requirement. This check is
  conservative for partial files; it cannot guarantee that concurrent disk
  usage or SDK temporary storage will never exhaust capacity.

Linux verification:

    cd ~/ai3d
    python3 -m unittest discover -s tests -p test_studio_model_hub.py -v
    cd apps/studio
    npm run build
    cargo test --manifest-path src-tauri/Cargo.toml
    npm run tauri -- dev

Windows verification requires a native Windows development machine, the
Tauri 2 prerequisites (including MSVC and WebView2), Rust, Node and Python.
Run the same npm and cargo commands in apps/studio. For the Python tests
run python -m unittest discover -s tests -p test_studio_model_hub.py -v
from the repository root.

Compare Hardware and Storage with the OS/vendor utilities, including
multi-GPU and integrated-only systems. Save preferences, restart, and
verify persistence. Windows detection has not been native-tested.

Next: capability execution probes, a per-model hardware compatibility
estimator and hardware-aware Hugging Face recommendations. These are not
yet implemented; UI-003 does not infer model fit from a file size alone.

### UI-003I — Shared machine profile

Hardware discovery now runs once at Studio startup, independently of project
discovery, and refreshes on request. The last detected profile is stored in
Tauri's per-user app configuration directory as hardware.json, alongside
settings.json, not in the AI3D repository. It contains a schema identifier,
capture timestamp, GPUs, driver evidence, CPU, RAM, drives and mounted-volume
capacity. A saved snapshot is labeled as such until refreshed. Free memory
and storage figures are measurements at detection time, not live guarantees.

All detected GPUs appear within one Graphics adapters panel, with one entry
per device using the same fields. Device identifiers and vendor-specific probe
evidence are under expandable diagnostics. Hardware settings and future
Model Hub consumers can use the shared client getHardwareProfile accessor;
the backend exposes hardware_cached and hardware_snapshot. Model ranking
and job scheduling are not connected to this profile yet.

Refresh the hardware page and restart Studio to verify the timestamp,
device list and cache persistence. The cache stays local; no telemetry upload
is added. Windows native testing remains necessary.

## UI-004 — Dependency Intelligence (initial inventory)

Runtime Manager has moved to **Settings → Dependencies**. GPU-related
software probes are under **Settings → Compute backends**. Opening either
section loads the last matching repository inventory and refreshes it using
read-only, bounded executable probes. Scan dependencies repeats the checks.
The profile is saved as dependencies.json in the Tauri per-user configuration
directory, alongside hardware.json and settings.json. This is an inventory,
not a dependency lockfile or proof of runnable workflows.

The scanner checks system/build tools, inference engines, separate Hunyuan,
Paint3D and Model Hub Python environments, Blender, .NET and interchange
source files. Python package checks use importlib.metadata without importing
ML libraries. Distribution metadata is not proof that imports or compiled
extensions work. GPU commands do not allocate inference tensors. Version
commands that fail or print only to stderr may be marked unverified.
Default profile paths, common locations and PATH are searched; custom CLI
profiles, arbitrary installations and some Windows registry installations
are not yet discovered. Windows support requires native testing.

Official download sources appear in dependency details. Prefer prebuilt
llama.cpp and stable-diffusion.cpp release artifacts, Blender LTS installers
or portable packages, and the .NET 10 SDK for Unreal interchange. Choose
OS, architecture and supported compute backend; verify driver compatibility
and any companion DLLs. Python inference environments still need their own
compatible packages and sometimes native extensions. Do not automatically
install a CUDA toolkit merely because a prebuilt CUDA runtime is needed.

Future installer: query upstream release manifests, select explicit pinned
assets, show byte sizes and licensing, verify publisher checksums/signatures,
extract safely into a managed versioned runtime directory, probe, then
activate. Never silently elevate, run installers or replace a working runtime.
The current implementation supplies official source guidance only; it does
not automatically download binaries, install packages or modify PATH.

Verification:

    cd apps/studio
    npm run build
    cargo test --manifest-path src-tauri/Cargo.toml
    npm run tauri -- dev

Open Settings → Dependencies and Compute backends. Verify the timestamps,
reported versions, package inventory and persistence after restart. Compare
results against the existing working CLI environments before installing
anything. Native Windows builds and functional runtime checks remain pending.

### UI-004C — Workflow-aware dependency management

Settings → Dependencies and Compute backends now support workflow selection,
All / Workflow needs review / Missing or unverified filters, and collapsible
categories. Git LFS and vendor compiler/diagnostic tools are optional for
production. Hardware manufacturer evidence is not compute compatibility.
An incomplete package inventory is a review item, not proof of runtime
failure. Integrated AMD graphics may be detected on an NVIDIA workstation;
this does not require HIP installation.

Executable overrides for supported runtimes persist in runtime_paths.json
in the per-user app configuration directory, scoped to the selected checkout.
A blank value resets automatic discovery. These paths configure detection,
not the existing CLI launchers or Model Hub execution; choose trusted local
executables. A missing configured path does not silently fall back.

Expand llama.cpp or stable-diffusion.cpp installation details and select
Find prebuilt releases to query the official upstream GitHub latest release.
The helper identifies archive candidates using OS, architecture and filename
tokens, ranks hardware candidates using the hardware profile, and displays
the official asset URL, size, release tag and publisher digest when provided.
Unknown platform/backend matches remain uncertain. No GPU compatibility is
guaranteed, and CUDA companion packages may still be required. Automatic
download, digest verification, safe extraction and activation are not
implemented. Network access to GitHub API and a working Python interpreter
are needed for this feature. No package upgrades are performed.

Run npm run build and cargo test --manifest-path src-tauri/Cargo.toml from
apps/studio and the Python release classification tests from the repository
root. Verify the workflow review filter, custom path persistence, and
release discovery on Linux and Windows before enabling installation.

## UI-005A — Installer build manager

From the AI3D checkout, launch the menu:

    python3 scripts/ai3d-build.py

On Windows use `python scripts/ai3d-build.py`. Direct subcommands are
`test`, `linux`, `windows`, `download`, `status`, and `native`.

- Linux x64: build .deb and AppImage on a native Linux host.
  Install the Tauri development prerequisites described above, and the
  AppImage tools/FUSE support needed on the host.
- Windows x64: request a native NSIS setup .exe from the Linux menu.
  Requires authenticated GitHub CLI (`gh auth login`), Git push access,
  enabled Actions, and a clean main synchronized with origin.
  Confirm BUILD to dispatch the installer workflow on main with the exact
  requested commit SHA. No temporary branches are created. The workflow
  verifies that its event SHA matches the request before checking out source.
  Inspect the build with status, and download only a successful artifact
  for the same local HEAD. Earlier push-triggered build artifacts remain
  discoverable while retained.
- Native Windows builds also work through the native menu command with
  Node.js, Rust MSVC, Python, Git and Tauri's Windows prerequisites.
- Builds use an isolated git archive of committed apps/studio source;
  local models, generated worlds, credentials and settings are excluded.
  Local tracked changes must be committed/stashed. Untracked lockfiles
  are excluded too. If package-lock.json or Cargo.lock are not committed,
  builds are not fully reproducible.
- Artifacts appear under dist/studio/<full commit SHA>/local-linux,
  local-windows, or ci-windows, with stable installer names and manifest.json
  recording size, SHA-256, version, and source commit. Downloads are
  checked against this manifest. These are integrity checks, not publisher
  signatures. Already completed output directories are reused only after
  verification. CI retains artifacts for 14 days.

UI-005A originally packaged only the Studio shell. UI-006A below supersedes
that checkout requirement. Processing runtimes remain separate. Model weights and licensed assets
are not redistributed. Python and inference engines are not bundled.
Windows SmartScreen warnings are possible for unsigned packages.
No public release or deployment is performed by this menu.

Verification from the checkout:

    python3 -m unittest discover -s tests -p test_studio_installer_build.py -v
    python3 scripts/ai3d-build.py test
    python3 scripts/ai3d-build.py linux

Then install the resulting Debian package using the full printed path
(`sudo apt install ./path/to/ai3d-studio-linux-x64.deb`) or execute
the AppImage. Verify Settings can register the existing checkout and
hardware/dependency detection works. Request and download the Windows
installer and smoke-test it on a native Windows machine. Signing,
version bumping, reproducible locks, publishing and clean-machine
bootstrap are subsequent milestones.

## UI-006A — Installer-owned workspace

The installer manager includes allowlisted first-party pipeline source and
configuration from the same Git commit as the application. Tauri packages
it as pipeline-payload/ resources. First launch provisions a writable
workspace under the platform's per-user local application data directory
(info.ai3d.studio/workspace), registers it in settings, and creates
outputs, models, runtimes, cache and logs. No Git, Node or Rust is required
on the destination. Existing valid development checkouts and managed
workspaces are preserved. Existing workspace source is not automatically
upgraded by a later installer; safe migration is pending.

Only text source/configuration from approved source directories is included.
Third-party checkouts, binary assets, model weights and generated worlds
are not redistributed. Python, Blender, inference engines, Python libraries
and optional .NET tooling are still external dependencies; automatic
runtime provisioning and functional validation are not implemented.
The allowlist may need refinement for non-text pipeline resources.

Use the build manager's test, linux, windows and download commands.
Confirm the payload staging count during the build, and smoke-test on a
machine without an AI3D checkout. The home screen should start with zero
projects, not a missing repository error. Inspect Settings / General for
the managed workspace path, and Settings / Dependencies for remaining
runtime requirements. Keep existing user output and model directories.

## UI-006B — Local inference providers and executable discovery

Settings / Inference providers detects llama.cpp and Ollama executables
from known installation locations, PATH and user overrides, and the
LM Studio lms CLI where present. It probes local server model-list APIs
on configurable loopback ports (llama.cpp 8080, Ollama 11434,
LM Studio 1234, other OpenAI-compatible 8000). Ports are conventions,
not service identity checks. No proxies, redirects, LAN or cloud
endpoints, credentials, model loading or inference requests are used.
Responses are bounded and timed out. Save one preferred provider and
ports in per-user inference.json; preference remains even when offline.
This config is not yet connected to actual inference jobs or Model Hub
assignments. No automatic provider substitution or server launch.

Settings / Dependencies / Asset processing / Blender / Installation
details now searches versioned directories under Program Files,
Program Files (x86), common per-user locations, default Steam paths,
Linux /opt and ~/opt, as well as PATH and existing configured paths.
Browse opens a native file picker for supported runtime overrides;
select blender.exe on Windows, then Save and rescan. This persists
the executable path for detection, not legacy pipeline execution.
Custom install locations, Store apps and other Steam libraries may
still need manual selection. Detection is not a Blender compatibility
test. No software installation is performed.

Run the Studio test menu, build installers, verify native dialogs
on both OSes, and test an installed/offline provider and a responding
local server. The new Rust HTTP client is loopback-only and the dialog
plugin is invoked through a constrained native command.

## UI-006C — Runtime locations and Windows npm detection

Settings / Dependencies and Compute backends allow manual executable
overrides for every executable-backed inventory entry, including Rust,
Cargo, Git, Node, npm, compilers and diagnostic utilities. Source-only
entries and the WebView2 status entry do not have executable overrides.
Rust/Cargo discovery also checks CARGO_HOME/bin or the user's .cargo/bin.
Windows Node/npm discovery checks standard Node.js installation locations.

On Windows npm is not the extensionless Unix shell script. Detection uses
npm.cmd (or an explicitly selected npm-cli.js) and runs the adjacent
node.exe with node_modules/npm/bin/npm-cli.js and fixed --version arguments.
It does not interpret user paths as cmd.exe shell commands. A native npm.exe
can also be selected. Nonstandard shim layouts may need further adaptation.

The new Managed installation locations panel and per-component installation
directory forms store preferences in install_locations.json under the
per-user app configuration directory. Default: the app local data
directory's runtimes subdirectory; per-component blank values inherit the
default. Choose an existing folder via Browse folder or enter a new absolute
subdirectory. Saving does not create, move, download or install runtimes.
Future managed installers must consume these preferences and check available
space, permissions, installer support, integrity and version conflicts.
System installers and third-party package managers may restrict destinations.

These are distinct from existing executable overrides in runtime_paths.json.
Test Node/npm discovery on a native Windows machine with Node in Program
Files and with a custom install; test Rust/Cargo manual paths; verify the
saved directory preferences survive app restart. The Windows-only npm
layout regression test is exercised by native Windows CI.

## UI-006D — Windows feedback and independent compute probes

Settings displays ordinary Windows drive and UNC paths rather than Rust's
canonical extended-length prefix. Internal checked_root continues to
canonicalize before filesystem access. Model Hub checks for the actual
helper script and invokes it directly with isolated Python and the
workspace as working directory; the dedicated Model Hub executable
override and environment take precedence over system Python. A missing
helper is reported explicitly. Settings / General / Use bundled workspace
switches to an installer-owned workspace without deleting or moving the
old checkout. The installer must contain pipeline-payload resources;
managed workspace source upgrades remain a separate milestone.

The Vulkan utility version parser now reads Vulkan Instance Version
instead of banner separators; nvcc reads its release line.
Settings / Compute backends / Test runtime availability separately probes:
- Vulkan loader and instance creation, physical device names and types.
- CUDA driver library initialization and device enumeration.
- HIP runtime library initialization and device enumeration, including
  known HIP_PATH, SDK and standard loader locations.
- SYCL device list using sycl-ls if available.
- Actual detected/configured llama-server --list-devices output.
- Native CPU process availability, not instruction-set compatibility.

Vulkan, CUDA and HIP native calls run in isolated child processes;
a driver crash or timeout is reported rather than a successful probe.
A missing compiler is not a runtime failure. System HIP discovery may
miss private runtime libraries inside a particular prebuilt package;
the llama.cpp package probe checks that executable's device list
separately. No compute kernel, model loading or inference is tested.
The shared utility runner retains stdout, not stderr; some package
diagnostics may be absent. SYCL without sycl-ls remains untested.

Run tests on both operating systems, then verify the installed Windows
package on a clean workspace. Test Model Hub inventory and Vulkan/HIP
enumeration on the AMD machine, and CUDA/Vulkan enumeration on NVIDIA.
Model Hub discovery/download still needs Python and huggingface_hub;
automatic dependency provisioning and actual inference jobs remain pending.

## UI-007A — Install missing Python packages in place

Supported missing Python distributions show an Install button in Settings /
Dependencies / Installation details. Confirm the target interpreter and
Studio uses that interpreter's pip on both Windows and Linux. This is an
existing-environment repair, not an installation of Python or creation of
a new virtual environment. Global Python is deliberately not modified.

Repair first resolves a wheel-only PyPI plan using pip --dry-run --report.
It rejects proposed replacements of any installed distribution, GPU
framework additions, non-PyPI wheels and missing SHA-256 hashes. It then
installs the exact resolved version/hash requirements with --no-deps,
checks existing distribution versions and rescans the inventory. Missing
transitive packages may be added. Network or compatibility failure is
reported in the UI. A failed install may leave newly added packages;
the operation is not a transactional rollback or a runtime/import test.

Initial allowlist includes Paint3D PyMeshLab, xatlas, OmegaConf, ordinary
Hunyuan3D wheel dependencies, and huggingface_hub in a dedicated virtual
environment. GPU frameworks, source-built extensions and local project
packages require their own installation workflows and are marked manual
setup. No package is installed during a scan; user confirmation is required.
The helper is embedded in the native executable, independent of the
workspace source revision. Existing environments with incompatible
Python or pip lacking report support need dedicated setup instead.
Regression tests exercise plan validation without network or mutation;
actual compatible wheel installation needs validation on each native OS.

## UI-007B — Windows discovery and workspace-independent Model Hub

Model Hub and runtime release metadata helpers are embedded at build time
from the committed checkout or installer pipeline-payload. They execute
with the chosen Python interpreter and the selected workspace, not an
import from workspace source. An older workspace missing the helper is
no longer a blocker. Missing or outdated pipeline catalogue configuration
produces a separate warning; model registry and Hub browsing remain
available (online Hub operations still require huggingface_hub).
No user files are replaced or migrated. This is not a full workspace
pipeline upgrade.

Rust and Cargo detection on Windows also queries the saved machine/user
environment through reg.exe, expands environment references, and checks
CARGO_HOME/bin and saved PATH directories on each explicit dependency
scan. Existing executable overrides take precedence. Rust and Cargo
override forms accept the executable itself, its containing directory,
or the installation directory containing bin. A process with a stale
RUSTUP_HOME or PATH may still need to be restarted for rustup execution.
Invalid path submissions preserve the input and show the error in the
corresponding form instead of the global dependency scan banner.
The saved environment query and native Windows build require verification.

Run the test menu and rebuild the installers. Verify the Model Hub on
the existing workspace without a clone, fresh PATH discovery on Windows,
and correction of an invalid executable override.

## UI-008A — Visual project launcher

Projects, Home and category pages load real PNG/JPEG previews on demand
for visible cards. The native decoder bounds image size and resizes
previews to at most 640x360. Existing preview.png, preview.jpg,
thumbnail.png, thumbnail.jpg, screenshot.png, screenshot.jpg,
01_reference.png and selected previews/ files are recognized. Choose
screenshot / Change preview in the selected project saves a small
studio-preview.jpg beside the output without changing source assets.
Missing or invalid previews retain category art; no synthetic thumbnails
are presented as actual project screenshots.

Select a world project and choose Open world viewer. The first built-in
profile is the existing outputs/unreal/world019u_pages and its exact
expanded008c atlas, audit, metadata, visibility, spatial, scene and POI
inputs. All referenced files must exist locally. Other world libraries
need an explicit studio-viewer.json in that project directory, with
workspace-relative manifest and audit keys, and optional metadata,
visibility, spatial_index, scene_index and poi_index keys. The spatial
and scene indices must be supplied together. No arbitrary commands or
automatic matching of unrelated world indices is accepted.

Studio invokes the existing terrain_viewer.py with the configured Python
interpreter, using an installer-owned copy when available. It binds only
127.0.0.1 with an OS-selected port and launches the default browser
after the readiness handshake. Only one Studio-owned session is retained;
Stop viewer or Studio shutdown terminates it. The original CLI viewer
remains supported. Confirm permission to inspect the local data when
launching. Logs are in the app local data logs/world-viewer.log file.

Capture preview in the terrain viewer saves a real PNG screenshot of the
current canvas. Select that downloaded image using Choose screenshot in
Studio. Refresh inventory to discover other externally created previews.
The first pass opens the existing browser viewer, not an embedded Tauri
viewport. Automatically generating previews for all output types and
launching architecture/character/EQG viewers are future milestones.

## UI-008B — Automatic previews across workspace categories

Home, Projects, Characters, Architecture, Worlds, Asset library and
Export center share the same visible-card preview queue. Existing saved
images always take precedence. When no valid PNG/JPEG exists, the
embedded project_preview.py helper uses the detected Python interpreter
and standard library to generate a 480x270 read-only preview:

- Worlds: actual world overview placement coordinates in plan view.
- Buildings, module kits and families: sampled vertices from an actual
  local representative GLB, respecting glTF scene node transformations.
- Settlement layouts and game packs: recorded building footprints.
- Exports: sampled vertices of supported native single-material EQGT v2
  terrain entries inside their PFS archives.
- Characters without a saved image: sampled local character GLB geometry.

These geometry/placement images are labeled Generated preview and are
not full textured screenshots. Missing or unsupported data retains
category art labeled Preview unavailable, with diagnostic details on
hover. Use Choose screenshot or Change preview to override any preview.
The generator does not follow arbitrary external asset references,
run project scripts, alter geometry or save generated thumbnails to
project folders. A scan refresh invalidates the in-memory preview cache.
The UI limits concurrent requests to two; native generation is serialized.
Large geometry and non-native EQG formats may exceed the supported budget.
Python is required for generation but not for displaying existing images.

Full textured automatic screenshot capture, full interactive viewers for
non-world categories and arbitrary world viewer profile discovery remain
separate milestones. Run Studio tests and install the rebuilt .deb or
Windows installer to validate the real local project library.

## UI-008C — Rust/Cargo execution diagnostics

A detected executable that returns an error stays Present, unverified.
The shared native probe runner now drains stdout and stderr separately,
includes bounded stderr in failure evidence, and applies its timeout to
output collection too. Successful machine-readable stdout stays separate.
Version probes may use stderr when stdout is empty.

Rust and Cargo probes on Windows use persisted absolute CARGO_HOME and
RUSTUP_HOME values when present, only in the child process. They run from
the user's home directory when available (inventory of the default
toolchain, not a project-specific build). RUSTUP_AUTO_INSTALL=0 disables
automatic installation for supported Rustup versions. No registry edits,
toolchain selection or installation are performed. Existing environment
values are retained when no valid persisted override exists.
If a Rustup proxy still fails, inspect its actual diagnostic, or compare
rustup show, rustc --version and cargo --version in a new PowerShell.
This does not assert that a discovered compiler can build Studio.

## UI-009A — Pipeline model location overrides

Model Hub / Pipeline models displays each expected component, default
location, effective location and actual file-presence evidence. Locate
file opens the native Windows/Linux picker for missing weights; Change
file replaces an existing selection. Users can also type an absolute
path and Save path. Use default clears a saved override. Selections may
be on another drive, and no files are copied or downloaded. The helper
checks the expected suffix and nonempty file existence, not model
identity, architecture, quantization, or inference compatibility.

Seven stable component IDs store overrides in pipeline_locations within
the workspace's existing outputs/.studio/model_hub.json registry.
Qwen generation and editing share the encoder and VAE IDs. A missing
overridden file is reported as missing without silently reverting to the
default. Existing registry files remain compatible. Runtime-managed
Paint3D weights do not have individual component overrides in this view.

This milestone changes Studio's inventory and persistent location
preferences. It does not modify config/default.json or wire those
preferences into the existing CLI pipeline; actual execution routing
and complete multi-file Hunyuan checkpoint validation remain pending.
Provider-managed Ollama models remain separate.

Run the Studio test menu and rebuild installers. On each OS, locate a
real existing compatible weight outside the default model directory,
refresh the inventory, restart Studio and verify persistence. Reset the
override and verify the original default path is displayed.

## Main-branch installer dispatch

The installer workflow uses workflow_dispatch instead of a push trigger.
Menu option 3 runs gh workflow run studio-installers.yml --ref main with
the expected_sha input, after checking that local main is clean and matches
origin. The workflow checks main and the requested SHA before building.
Use the Actions page's Run workflow button to request the current main
commit manually (the expected_sha input may be left blank in that UI).
Menu options 4 and 5 support direct dispatch runs and retained legacy build
runs. Artifact verification still checks exact commit, platform, size and
SHA-256. No new Git branches are required.

## UI-010A — Embedded project workspace

Opening any project card (including Home, Projects and Asset library)
replaces the central browser with a full-size project viewport. The
sidebar stays visible. Back to projects restores the source list.
Navigation disposes the renderer and stops the Studio-owned world session;
unrelated async updates do not recreate the active viewport.

Worlds with a complete viewer profile embed the existing loopback terrain
renderer in a sandboxed iframe. Studio no longer opens the default
browser. The terrain server permits only the packaged Studio and local
development origins to frame its Studio session; standalone sessions
remain frame-denied. Native WebKitGTK and WebView2 embedding, pointer
lock, fullscreen and screenshot download behavior still require testing.

Characters and architecture enumerate bounded project-relative GLB and
PNG/JPEG assets and open a representative GLB using bundled Three.js,
with asset selection, orbit/pan/zoom, fit and animation playback. Image
previews are resized JPEGs. No remote/external GLB resources are loaded.
GLBs over 128 MiB, unsupported compression formats and malformed assets
may not open. The Geometry overview button uses sampled coordinates
from the existing preview helper; worlds without complete profiles and
supported EQG exports default to this read-only point-cloud view. No
full EQG material reconstruction, complete modular scene assembly,
mesh editing or pipeline execution is implied. User files are not
modified except when explicitly choosing a project screenshot.

The implementation is shared by Windows and Linux and introduces a
bundled Three.js dependency (no CDN at runtime). Verify on both native
installed applications. Test switching between worlds and characters,
back navigation, camera retention, and process cleanup.

## UI-010B — Provider models in Model Hub

Model Hub opens on Provider models and queries the same configured loopback
servers as Settings / Inference providers. Reported model IDs can be
registered for a user-declared reasoning, vision or embedding capability,
then selected under Assignments. Re-registering an identical server endpoint,
model ID and role reuses the existing entry. No Ollama blob path or file
copy is required. The Pipeline models tab remains a separate inventory of
image diffusion, VAE, encoder and 3D checkpoint files. A provider API listing
is not evidence of a supported capability or successful inference. Actual
inference routing remains pending; Windows and Linux GUI validation required.

## UI-010C — Storage and model download destinations

Windows physical disk inventory prefers Get-Disk BusType and retains a
legacy CIM fallback. Mounted volume labels, filesystems and Windows logical
disk provider evidence may identify possible cloud-backed or network volumes.
Drive letters alone do not establish cloud backing; virtual capacity is not
a guarantee of local storage availability.

Model Hub / Discover allows an existing absolute Hugging Face cache
subdirectory to be selected with a native folder picker or saved manually.
The workspace registry remembers this preference. Use AI3D default resets it to
<workspace>/models, which is created on a confirmed download if missing.
Downloads pass the chosen cache_dir to the SDK and check the resolved
filesystem immediately before transfer, including the resource-policy
reserve. All Model Hub downloads request that the SDK disable Xet to avoid
an independent Xet cache. SDK version behavior and native transfers require
validation. Existing weights are not moved or deleted; choosing a different
cache may download another copy. This does not reconfigure Ollama's storage.
Cloud-backed destinations may report virtual free space; a local SSD is
recommended. Space checks cannot reserve disk capacity against other processes.

## UI-010D — Hardware accounting

Hardware displays physical cores separately from logical processors. Windows
queries Win32_PageFileUsage, converts each page file's reported allocated
size and current usage from MiB to bytes, and sums both values across all
files. The display separates allocated, used and unused space and includes
individual page files. A failed query or legacy cached profile leaves the
per-file display unavailable rather than presenting an estimate as measured
usage. Linux retains its sysinfo swap accounting. These are snapshots, not
continuous telemetry.

Dedicated and shared graphics memory remain separate. CUDA diagnostics
report No NVIDIA GPU detected when the inventory contains known non-NVIDIA
adapters only; this is not a CUDA execution test. Vulkan and HIP execution
are not inferred from device presence. Renderer context evidence remains
separate from compute diagnostics. A regression fixture covers the two-page-
file example (4096 + 32768 MiB allocated, 89 + 58 MiB used), empty results,
duplicate rows and invalid usage. Native Windows validation remains required.

## UI-011A — World menu and overlay panels

The shared terrain viewer now fills its available viewport in both Studio
and standalone mode. Six menu buttons (View, Navigation, Camera, Streaming,
Tools and Diagnostics) open one independently scrolling overlay at a time.
All panels start closed. Clicking the active menu, Close or Escape closes
it without rebuilding the renderer. Walking actions also dismiss the panel.
The tile overview, inspection, native edge comparison and probe results
remain accessible in Diagnostics; the compact status bar shows the current
terrain summary and renderer status. Existing control IDs, event handlers,
world data and camera state are retained; only the former Hide diagnostics
button behavior is replaced by the Diagnostics panel toggle. No new authoring
capabilities are implied. The overlay pattern is the intended design for
other Studio editors, but this milestone applies to the world viewer only.
Static layout regression tests check panel defaults and control placement.
Native WebKitGTK/WebView2 interaction and viewport sizing still need testing.

## UI-012A — Provider model capability discovery and smoke tests

Model Hub / Provider models includes Detect for one model and Detect all
capabilities for responding providers. Ollama uses /api/tags, /api/show
and /api/ps for installed model identity, reported capabilities, family,
quantization, parameter size and observed residency. Newer llama.cpp
routers expose modalities and status from GET /models; other compatible
providers may expose modalities through /v1/models. Text output alone is
not taken as evidence of completion support because it may be a legacy
compatibility default. No metadata requests intentionally load models,
download weights or execute inference. Older or incomplete APIs can
leave capabilities unknown. Metadata results are persisted by provider,
endpoint and model ID in model-capabilities.json in app configuration,
with observation timestamps and Ollama digest when supplied. Cached
results are historical and can be refreshed after a model replacement.

Suggested roles use reported capabilities; unadvertised roles can be
registered after explicit manual-declaration confirmation. Registration
continues to support multiple role records for the same model and
endpoint. Test model requires confirmation and sends only a fixed
text or embedding request to the configured loopback API, one test at
a time per Studio process, with a 120-second inference timeout. The
server controls loading, eviction, retention and any upstream routing.
Cloud-tagged Ollama models are excluded. A response is a smoke test,
not a performance, reasoning quality, vision or tool-use benchmark.
No arbitrary remote URLs, proxies or redirects are used. Test results
are displayed for the session. Pipeline execution routing, local
standalone GGUF/Hugging Face metadata classification, and multimodal
functional tests are still separate milestones. Native tests on both
operating systems and real providers are required.

## UI-013A — Managed portable dependency installation

Settings / Dependencies now offers Install next to missing Git LFS and
Ninja entries on Windows and Linux (x86-64 and ARM64 release selection).
The native installer requires neither Python nor administrator privileges.
It resolves the official latest stable GitHub release for the platform,
requires a published SHA-256 digest and bounded archive size, presents
the exact version, source, digest and destination, and requires confirmation.
The selected runtime directory is respected, with a version-specific
ai3d-<id>-<tag> subdirectory. Downloads are staged on the destination
filesystem, size/hash checked, and only the expected regular executable
is extracted; arbitrary archive paths and installer scripts are not used.
Studio probes the version, registers the absolute executable path in its
workspace runtime overrides, and rescans. An existing detected executable
or existing version directory is never intentionally overwritten. Failed
downloads or validation leave the staging directory cleaned up. Network
or TLS failures and unavailable publisher digests fail closed.

This is a Studio-managed portable binary, not a system-wide install.
Git LFS still needs Git and explicit repository/user filter configuration
when used outside Studio. The global PATH is unchanged and current CLI
pipeline consumers do not automatically use the Studio overrides.
Python, Git itself, Blender, GPU SDKs, Node/npm, Rust/Cargo, CMake and
backend-specific inference binaries require additional install recipes.
Missing unsupported entries are labeled rather than given a fake
installation action. Native release installation on both operating
systems and new Rust regression tests require local verification.

## UI-013B — Image runtime visibility in Model Hub

Provider models and Settings / Inference providers now include a separate
stable-diffusion.cpp image runtime card, even if the executable is missing
or no model files have been configured. Discovery uses the same sd-cli
probe and path override as Dependencies, including configured sd_cli,
workspace build/runtime directories, home build directory and PATH.
The card shows executable status and reported version; Model Hub also
shows file-presence counts for stable-diffusion.cpp catalogue recipes
and links to Pipeline models. This is standalone CLI discovery, not an
OpenAI-compatible language server. It is not selectable as the default
LLM/VLM provider and does not participate in text/embedding tests or
server capability detection. No image generation is invoked. Installed
but offline LLM/VLM executables are also retained in Provider models.
Image generation tests, runtime installation, and execution routing are
separate work. Native validation remains required.

## UI-013C — Pipeline model categories

Pipeline models are grouped by their declared recipe role, with sections
for image generation, image editing, 3D geometry generation and texture
generation. Additional recognized roles and an unclassified fallback
appear only when matching recipes exist. Type filter buttons show recipe
counts and select a single section or all sections. Section summaries
distinguish complete file-presence probes, missing files and runtime-managed
weights without claiming functional readiness. Existing per-component
locations, file probes and repository browsing remain unchanged. This is
a presentation-only change; no models are loaded or downloaded.

## UI-013D — Windows GUI startup

The release Studio executable uses the Windows GUI subsystem so launching
from the Start menu, desktop shortcut or Explorer does not allocate a
console window. Debug builds retain their console for development.
Existing background process launches use CREATE_NO_WINDOW and retain
explicit stdout/stderr pipes (or a viewer log); the compute-probe child
continues to communicate through redirected handles. Linux is unchanged.
Rebuild the Windows installer and reinstall to apply the executable
subsystem change; verify startup and background scans on Windows.

## UI-014A — Hardware-screened model discovery

Pipeline models no longer displays missing recipe placeholders as installed
models. A configured recipe is shown in local inventory only when its primary
weight file is present; separately registered local weights with a declared
role also appear. Missing recipes and runtime-managed configurations remain
under Configure existing weights / recipes. All capability sections exist
even on a fresh workstation.

Find models for this machine requests the same fresh native hardware snapshot
as Settings / Hardware and saved RAM/VRAM/offload budgets. The embedded
Hugging Face helper queries category tags (and GGUF search for text/image
categories; Paint3D name search for textures), includes configured recipe
families, and inspects bounded repository metadata and actual weight-file
sizes. One GPU is selected; dedicated memory is capped by measured free VRAM
when available. Shared VRAM, page files and swap are excluded. A heuristic
reserve of 25% or at least 1 GiB per pool is subtracted. Offload candidates
are only potential fits; backend/model support is not verified. Missing or
ambiguous metadata and oversized weights are hidden by default, with an
explicit reveal action. The selected weight size is not the total model
footprint, and 3D/texture models without an exact configured primary checkpoint
are reported unknown. Model architecture, companion weights, activations,
precision, resolution, runtime/backend compatibility and inference success
are not established. Search covers at most eight repositories per category,
not all of Hugging Face. Results are dated observations; refresh before
changing decisions. Network errors are shown. No downloads run automatically.

Select Install on a candidate with a known weight file to review its pinned
revision, size and destination. Choose files for candidates without a unique
weight. The confirmation includes a custom folder picker and a reset to the
AI3D workspace models directory. Confirmed downloads continue through the existing license acknowledgement,
revision and storage checks. The selected candidate's category is declared
on newly registered GGUF/safetensors files. This does not replace recipe
components or wire execution; configure exact companion files separately.
Native and live provider testing remain necessary.

## UI-015A — Image generation settings foundation

Settings / Image generation (also accessible from Characters / Generation
settings) stores reference width, height, steps, CFG scale, seed, preview
mode and update interval in the Studio application settings. Older settings
files load the existing pipeline defaults and projection preview every two
steps. Restore defaults fills the form; Save persists it.

The independent CLI can opt into intermediate previews with
`--preview-mode proj --preview-interval 2`. The reference, each generated
view and each sharpened texture view have distinct `*.preview.png` paths
in the run directory. CLI preview defaults to none to preserve existing
behavior. The installed sd-cli must support the selected preview mode.
Existing resume fingerprints are unchanged; cached stages do not generate
new previews.

This is the configuration and CLI foundation only. Studio does not yet
launch jobs, watch intermediate files, implement cancellation or verify
backend preview support. Saved GUI settings will be passed to the future
job runner; they do not silently change independent CLI execution.

## UI-015B — New character design drafts

Characters / Create New opens the two-prompt editor. Save draft creates a
new output directory with character_design.json and snapshots the saved
image generation preferences. Existing output directories are never
replaced when creating a draft. Draft cards reopen the saved design;
reference and mesh artifacts take precedence once present. Unsaved changes
can be resumed from Characters during the current session. Generation and
live preview execution are not implemented by this milestone.

The character editor explicitly reports whether applying saved generation
settings changed the design or whether it already matches. A shortcut
returns from generation settings to the current character without losing
its prompt text. Applying settings does not start a job or persist a draft.

Characters has All characters, Drafts and Generated library filters with
workspace counts. Drafts display a distinct card without requesting a
nonexistent thumbnail. Browse drafts in the editor returns to the saved
library and refreshes the workspace scan. Saving reports the design path
and selects Drafts as the next library view. Unsaved designs remain in
session memory only; generated outputs remain in Generated.

## UI-015C — Character pipeline execution (Linux first)

Open a saved character, select Manual (one stage), Guided (next review
checkpoint, the default), or Automatic (all remaining stages). The Studio
job controller invokes the existing Python generate pipeline with
`--resume --stop-after` for each stage; stage checkpoints are persisted in
`.studio-job.json`, and process output in `.studio-job.log`. The Job Manager
lists jobs and provides access to their designs. Supported intermediate
images are decoded into the preview panel; completed reference/view images
can be selected independently. Existing project inspection opens generated
assets. Guided execution pauses after reference, views, shape, paint, game,
rig and report; no approval is implied by automatic execution.

The first executable implementation targets Linux with a user systemd
manager and the existing CUDA Qwen backend. A single scope contains the
worker and its subprocesses, uses the saved RAM budget or 10 GiB default
and a 1 GiB swap limit, and can be stopped from Studio. This scope applies
across the entire pipeline. A workspace lock rejects concurrent Studio
workers. Windows execution is explicitly disabled until native process-tree
and memory control are implemented and tested. Other GPU backends are not
automatically selected. Model Hub registered image component locations and
configured dependency paths are consumed; the Hunyuan checkpoint directory
and Paint3D package/configuration still follow the pipeline's conventions.
Design editing is locked after execution starts; protected completed stages
cannot be silently overwritten when fingerprints change. Regeneration,
rollback and editing after generation are future work. External CLI jobs
are not covered by the Studio lock. Existing managed workspaces may retain
older pipeline sources; use the updated development checkout until a safe
managed-workspace migration is available.

## Hardware-aware stage resource policy

Settings / Performance enables the live RAM clamp by default. Existing
settings migrate automatically. Global RAM/swap ceilings and per-engine
ceilings are saved separately from character designs. The Linux worker
refreshes /proc memory and swap counters before each stage and changes its
own systemd scope's MemoryMax and MemorySwapMax, retaining scope-wide
cancellation. The clamp reserves 2 GiB by default, limits nominal ZRAM
allowance to half the effective RAM ceiling, and does not sum VRAM or
shared GPU memory with RAM. Requested default RAM/swap GiB: Qwen 10/1,
Hunyuan 12/4, Paint3D 12/8, Blender 10/4. These are ceilings, not verified
minimum requirements; swap compression is workload-dependent. Policies
are captured at job launch. Save changes and resume a paused/failed job.

Model Hub uses the shared memory-envelope calculation for weight screening;
its overhead allowances remain separate from stage execution limits. The
VRAM preference is not an enforced GPU cap. Current GPU-dependent recipes
require CPU offloading; disabling it blocks those stages. Job status
records effective limits and sampled cgroup counters; peaks are scope
lifetime peaks. If the guard blocks execution, completed stages remain
intact. Systemd OOM reports are classified when the scope result or journal
contains OOM evidence. Generation quality is not changed automatically.
Native Linux runtime verification and GPU-specific parameter estimation
remain necessary; Windows execution remains disabled.

The native hardware inventory is refreshed at launch; the worker refreshes
Linux RAM/swap and, where available, NVIDIA memory counters before GPU
stages. The GPU figure is a one-adapter screening envelope, not a mapped
CUDA device or enforced allocation limit. The worker reports the applied
RAM/swap ceilings in the job record rather than modifying the quality
profile or stage fingerprints.

Completed Studio character jobs open in the embedded 3D project editor
with the final 07_rigged.glb selected automatically. Completion is based
on the full saved ten-stage checkpoint plus a nonempty final rig, not
merely on the existence of a design file or partially generated mesh.
The active character creation page transitions after completion; jobs
finished while another page is open do not interrupt that page. Character
library cards and Job Manager refresh discovery before routing, so drafts
and unfinished managed jobs remain resumable. Inspect generated assets
can still open partial outputs explicitly. Original designs and job logs
remain on disk.

Character library preview cards include a three-dot action menu. Delete
removes the character from the visible library by moving its entire output
directory into outputs/.studio/character-archive (not permanent deletion).
Regenerate requires an existing saved character design, creates a unique
name such as pilot_regen_2 with the same prompts and generation settings,
and starts a new automatic pipeline when execution is supported. Original
assets and checkpoints stay intact. Library mutations refuse active jobs
and use the same Linux workspace flock as the generation worker. Legacy
characters without saved designs can be archived but not regenerated.
Archived projects can be recovered manually by moving their contained
character directory back into outputs under its original unused name.
The regeneration version preserves the saved seed for reproducible
comparisons. If the initial native job snapshot cannot be obtained or
execution is unsupported, the new draft remains saved for manual launch.

## Mandatory turnaround review

All Studio execution modes stop after the four initial views, before
cutout and reconstruction, and again after the four HD views, before
game-mesh texture projection. Inspect final decoded images side by side.
Check that anatomical sides, head/body orientation, identity, clothing
and pose agree. Regenerate a rejected initial side/rear view or any HD
view with a new per-view seed. The other images are reused through
existing stage fingerprints. The initial front is the shared reference;
to replace it, generate a fresh version rather than invalidating the
other views silently. Approve all four views to continue. Completed
earlier checkpoints stay protected; finished characters are not modified.
This is a human quality gate, not a trained automatic orientation detector.
Direct CLI execution remains unchanged unless a redo flag is specified.

## WI-001A: world project lifecycle (recoverable removal)

In Worlds, open the three-dot card menu to open a world, inspect its project information, or delete it from the active library. Delete displayed worlds applies only to the currently filtered list and confirms the exact names before starting. Operations run sequentially, stop on the first failure and refresh the inventory; earlier successful moves remain archived.

Removal is an atomic directory rename for each recognized direct-child library under `outputs/unreal`, into `outputs/unreal/.studio-world-archive/<unique-id>/<original-name>`. The archive is outside active discovery. It does not reclaim storage, delete external terrain/profile dependencies or inspection reports, alter hard-linked geometry belonging to other libraries, or access original game files. A matching embedded viewer session is stopped before the move. The native action rejects aliases, unrelated projects and changed workspace roots. Open **World archive** in Worlds to see archived names, file counts, logical bytes and (on Unix) allocated blocks belonging to singly-linked files. These estimates are not guaranteed reclaimed space; batch deletion of shared hard links can reclaim more than their individual estimates, and filesystem compression, snapshots and open handles can change actual storage usage. Windows shows logical size only. Restore refuses an occupied original name. Permanent deletion of one or all displayed archive entries requires typing DELETE. Purge is scoped to recognized archived world folders and refuses symlinks, unexpected special files, Windows reparse points and cross-device descendants. A filesystem error can leave a partially purged archive; Studio reports the failure rather than claiming success. Keep external dependency reports until a later ownership-aware cleanup feature; legacy profiles do not establish exclusive ownership.

Native regression: `cargo test --manifest-path apps/studio/src-tauri/Cargo.toml archive_world_preserves_other_projects_and_external_reports`.

## WI-001B: Steam game discovery

In Worlds, click **Import World**, then explicitly click **Scan Steam Games**.
Studio reads local Steam metadata on Linux (including Flatpak and common
Steam roots) and Windows (registry and standard installation paths). It reads
registered secondary libraries and verifies the directories recorded by
appmanifest files. Choose **Browse Steam Library** to include an additional
library containing steamapps. Results are filterable by game name, App ID or
installation path; selecting a result shows its local source and build ID.

This native read-only stage does not run games, contact Steam, download images,
mount archives or extract geometry. A manifest and existing directory establish
an installation candidate, not proof of complete files or importability.
Missing libraries and malformed metadata are reported. Other launchers,
engine identification, local artwork, asset scan and map enumeration are
follow-up stages. Tests: cargo test --manifest-path apps/studio/src-tauri/Cargo.toml steam_discovery.

## WI-001C: game asset discovery and mounted map index

Select a Steam game, then click **Scan Game Assets**. Studio verifies the
installation again, looks for cooked Content/Paks directories, reports
container counts and logical bytes, and identifies the known Dune adapter
from the installation name and directory layout. Unknown games do not
silently receive a guessed engine version. Choose a detected container folder
(the sole folder is preselected). Click **Discover Maps**, confirming your
authorization to inspect the source. The existing Unreal adapter returns
actual mounted .umap paths from a temporary index, with diagnostics. Filter
or select a package candidate. This is not proof of a complete world;
inaccessible containers are not bypassed.

If the adapter has not been built, use **Prepare Unreal Adapter** explicitly;
this runs dotnet build and may restore dependencies over the network.
The .NET 10 SDK is required for preparation, and the .NET 10 runtime for
indexing. The game remains unchanged. Map dependency analysis and geometry
reconstruction are subsequent stages. Native regression:
cargo test --manifest-path apps/studio/src-tauri/Cargo.toml world_source.

## Local 3D asset kits

Open **Asset library → Import ZIP** and choose a downloaded asset kit. The importer preserves relative paths, model files, textures, sidecars and accompanying documents in `assets/kits/<kit-id>/content/`. A sibling `kit.json` records the archive name, SHA-256, counts, model paths and potential license documents. The original ZIP stays unchanged. Reimporting the same named archive returns its existing kit. Archives with traversal paths, special files, conflicting entries, more than 20,000 entries or over 2 GiB unpacked data are rejected. Partial imports are not published. The asset library is local and excluded from source control. Browse/filter imported models in Studio; preview, material validation, license approval, scene placement and SpaceNova publishing remain future features. A detected license document does not establish permission to redistribute.

### Visual asset browsing

Imported assets and pipeline outputs now have separate tabs. Open a kit to browse a paginated grid of local model thumbnails. Explicit format-folder variants with the same remaining path and basename are grouped heuristically (not mesh-equivalence verified); name-based categories can be filtered. GLB and glTF previews are supported, with other formats retained as source files. Relative buffer and texture dependencies are read only from the registered kit; external network resources are refused. Thumbnails are generated lazily with one reused renderer, kept in a bounded in-memory cache, and are not persisted across sessions. Click a model to orbit, zoom, pan and inspect its source-unit bounds, triangles, meshes and materials. No original files are rewritten. License review and publishing are still manual/future; drag-and-drop, rename/delete and non-glTF conversion are not implemented in this phase.

### Language and vision discovery in Pipeline models

The capability overview now includes responding provider model IDs, unclassified provider models, metadata observations, manual role registration and existing default assignments. Use **Detect providers** and **Detect all capabilities** to refresh metadata; no inference is started by these actions. A separately confirmed test can exercise text or embeddings, not vision yet. **Scan local models** checks bounded model directories for GGUF signatures, excludes registered and known pipeline-component paths, and labels possible companion/shard files separately. Unclassified weights need explicit role registration; no architecture or vision support is inferred from names. Use **Locate model file** for weights elsewhere. Registered weight files alone are not runnable providers. Hugging Face searches remain explicitly user-triggered.

### Inference queue (first milestone)

Job Manager now displays a persistent, native queue of character generation requests. Requests from the existing character pipeline buttons enter the queue; the scheduler is driven by a native thread, not the currently visible page. One character generation scope may run at a time. Pause prevents new dispatch, Resume enables it, Move next promotes a queued request, and Cancel stops only an owned scope or removes a pending request. Existing character review and checkpoint semantics are unchanged. History cleanup does not delete generated assets. The queue file is in the Studio application configuration directory; Linux holds an exclusive queue lock, checks user systemd scopes across workspaces, and persists scope identity before launch. Requests belong to their original workspace and are dispatched only while it is selected. Pending requests pause on restart, and uncertain dispatches are reconciled without automatic replay. The saved character design digest is rechecked before dispatch. A restarted Studio cannot cancel another session's scope through the queue. This release does not yet schedule standalone LLM/VLM jobs, resolve Model Hub defaults for execution, implement generic job DAGs, measure post-job VRAM recovery, or enable Windows generation. Existing character resource policy and systemd supervision are reused; no global RAM/cache/swap clearing is performed.

### Cross-platform model discovery

In Model Hub / Pipeline models, use Add model folder to include additional directories (including Windows secondary drives), then Scan and classify local models. The bounded scan includes the workspace model folder, configured download folder, home models and llama.cpp models, LM Studio's .lmstudio/models and .cache/lm-studio/models, and Hugging Face's default hub cache and inherited HF_HOME, HF_HUB_CACHE, HUGGINGFACE_HUB_CACHE and XDG_CACHE_HOME settings. Standard HF snapshot aliases within their own repository blob store are supported without copying weights; ordinary external links are skipped. Offline Ollama manifests are listed from OLLAMA_MODELS or the standard home store, with blob size/presence checks only; start Ollama separately and detect provider capabilities to register its models. Removing a scan folder retains models and defaults. Windows runtime probing also consults common installation paths and the saved Windows PATH for llama-server, ollama and lms. Custom runtimes still require configuration when not found. Discovery is not runtime compatibility testing. The scheduler remains Linux-only. Windows CI runs model hub and character compatibility regressions on Python 3.10, builds the frontend and runs native Rust checks; installer builds remain on main under the existing release policy.


## WI-002A — SpaceNova Earth import and planetary zone index

In **Worlds**, select a cube-sphere **Zone level** (L5 by default), click **Import World**, and choose the local SpaceNova terrain pack directory (typically `~/.cache/sunracer/terrain/etopo2022-l5`). No game process, network access, Blender, Wine or AI model is needed. The importer supports the SpaceNova Earth format 1, cube-bilinear-v1, signed little-endian int32 decimetres, 33×33 samples and L0–L5 source packs. It validates the complete manifest, expected filenames, exact file sizes, SHA-256 and no-data counts before publishing. Attribution and source revision are preserved in the copied manifest; review source terms before distribution. The original directory is unchanged.

The imported project is stored under `outputs/unreal/Earth` to preserve the existing managed world archive location, not because it is an Unreal world. Its separate `ai3d.planetary-world.v1` index schema records a compact global quadtree zone level and count. The `terrain/` directory contains the validated independent copy. A duplicate Earth import is refused; archive/restore and recoverable deletion operate on the copy, not the original SpaceNova files. To choose a different segmentation level, archive the current imported Earth and reimport. Zone IDs have the form `earth/<face>/L<level>/<column>/<row>`. All six faces are represented and each level covers the full globe; this is an implicit registry, not millions of individual files. L5 has 6,144 zones; L9 has 1,572,864; L10 has 6,291,456. Cube-sphere zone dimensions vary by location. Levels beyond the source resolution are virtual subdivisions, not new elevation samples.

Opening Earth renders the six L0 relief meshes in an embedded Three.js view. The 15× visual elevation exaggeration and elevation colors are not export geometry, land-cover or water classification. Click on the globe or enter face/column/row to inspect a zone ID, approximate geographic center and source parent tile. No dynamic higher-detail streaming, regional Copernicus import, cross-zone mesh edge generation, settlement import or EQG compilation is implemented in this milestone.

Regression commands:

    cargo test --manifest-path apps/studio/src-tauri/Cargo.toml planetary_
    npm --prefix apps/studio run build

Real dataset import, native Linux/Windows application testing and GPU rendering still require verification.


## WI-002B — Adaptive planetary globe and local zone reconstruction

Existing Earth imports remain valid; no reimport is needed. Open **Worlds → Earth**. Scroll to zoom: the global globe automatically swaps uniform L0–L3 meshes with hysteresis, bounded requests and no mixed-LOD seams. Higher L4/L5 terrain is available by opening a selected zone, not through seamless global zoom. L3 is capped at six stitched 257×257 grids (786,432 triangles); old meshes are disposed. A failed load retains the previous level and offers retry. The globe uses 15× visual elevation exaggeration and approximate relief colors.

Enable **Zone grid** to display the cube-sphere boundaries (capped at L5; finer segmentation still has a precise selected outline). Enter latitude/longitude and press **Go** to center the camera and select its zone. For Continental Gateway use 45, -110; at L5 the expected address is `earth/pz/L5/0/21`. **Open selected zone** loads the validated source tile, or reconstructs virtual subdivisions using the same fixed b–c triangle interpolation as SpaceNova. A local 33×33 mesh (1,089 vertices, 2,048 triangles) uses a spherical east/up/south tangent frame, scene units in kilometres and equal horizontal/vertical scale. The info panel gives local bounding dimensions and the raw elevation range. Wireframe, fit and return-to-globe controls are available. Source data are read-only. No-data zone samples fail closed. Actual EGM2008 heights are treated as radial offsets pending a formal geodetic datum policy; this is not yet export-ready authoritative geometry.

Tests:

    node --experimental-strip-types --test apps/studio/tests/planetaryMath.test.mjs
    cargo test --manifest-path apps/studio/src-tauri/Cargo.toml planetary_
    npm --prefix apps/studio run build

The L5 global source remains coarse (hundreds of kilometres per zone and kilometres between samples); this milestone does not import the local Copernicus region, provide continuous surface traversal, or generate EQG files. Native build and real data/GPU validation are required.


## WI-002C (first increment) — Sparse content zones

By default the Earth globe shows the geographic base with only the detected authored content zone outlined in green. **All terrain zones** restores the complete geographic grid and permits terrain-only selection. Studio probes the known local SpaceNova native-client package at `~/SunRacer/clients/tauri/dist/ui/settlement-assets`; **Locate settlement assets** can select a different local directory. The probe requires the expected six Continental Gateway building IDs/types, layout digest, bounded footprints, finite transforms, safe relative model names and valid GLB container headers including infrastructure. It does not verify all model payloads, check server collision parity, import assets, execute game code or infer licensing. The canonical development anchor is 45°, -110°, as defined in SpaceNova's SurfaceRegions; the displayed zone is the anchor's cube-sphere cell, not an exhaustive footprint intersection. Currently the only supported authored site is Continental Gateway, detected anew per session; a missing or invalid package shows no registered content zones. Custom folder choices are session-local. This is an availability overlay, not a persistent general-purpose settlement catalogue. Regional terrain import, building placement/rendering, vegetation and EQG compilation are still pending.

Run the existing `cargo test --manifest-path apps/studio/src-tauri/Cargo.toml planetary_` regression suite and frontend build, then verify with the actual staged settlement package.


### WI-002C — Content zone navigator

The planet editor now defaults to **View → Content zones only**. **Content zone** lists unique tile addresses that have detected settlement packages; sites sharing a tile are grouped in one option. **Settlement** lists the sites in the selected tile, with building counts. Selecting either dropdown focuses the globe; **Open selected zone**, beside the settlement dropdown, immediately opens its terrain. The duplicate toolbar action and Locate selected button have been removed. Globe selection synchronizes the dropdowns. Use **View → All terrain zones** for unrestricted terrain inspection. Face/row/column, geographic coordinates and package browsing are in the collapsed **Advanced navigation & content sources** section. Markers scale with camera distance to reduce visual clutter. The catalogue UI supports multiple sites, but the native discovery adapter still supports only Continental Gateway; no arbitrary package/site registration, building rendering or EQG export is added here. No existing terrain data changes or reimport required.


## WI-002D — Continental Gateway regional reconstruction (first increment)

Opening the detected Continental Gateway content zone now attempts to open a settlement-scale reconstruction automatically. The **Perspective** dropdown switches between Geographic zone (existing spherical coarse mesh), Regional terrain (16 × 16 km), and Settlement (camera focused near the original development anchor). **Focus settlement** resets to the human-scale scene framing; layer checkboxes control terrain, buildings/infrastructure, and vegetation. Navigation is orbit/pan/zoom, not collision-aware walking. Returning to the globe disposes the regional scene. The imported planetary data remain unchanged.

The read-only reconstruction loads existing generated files from `~/SunRacer/apps/sunracer_web/assets/js/game`, the matching server `apps/core/priv/terrain/earth_arrival.b64`, and the detected staged settlement package. It parses generated JSON literals, not executable game scripts. The Copernicus-derived 323 × 323 grid must match the server payload and client SHA-256. The original east/up/south metre frame, relative EGM2008 datum, 70m graded landing pad, 530m blend and fixed diagonal interpolation are retained. The regional mesh uses 50m source sampling outside the central 2km × 2km patch and 10m gameplay sampling inside it; the latter adds interpolation, not measured elevation detail. The seven staged GLBs (six buildings and infrastructure) use the game's original coordinate transform and yaw. GLB headers, bounded sizes and embedded-only URI policy are checked; staged packages lack individual asset hashes, so full original-pack provenance and server layout/collision parity are not established. Doors are shown in the model's default pose. Grass/rock use original validated texture maps with approximate slope-based assignment rather than the original triplanar shader. The optional WorldCover grid and original pine/fir impostors use the deterministic game placement rules in a 3.5km square around the settlement, capped at 10,000 crossed-plane instances; actual near/middle tree GLB rendering remains pending. Missing optional packs are shown as warnings; missing required terrain or building data keeps the original coarse zone available.

No assets are copied into the AI3D world archive, no source files are modified, no game runtime is required, and no EQG archive is generated. This is a local read-only preview, not yet an editable or portable regional world. Check third-party asset rights before export or distribution. Run the Studio build and regression tests; verify the real local scene, camera, texture decode, vegetation and model placement visually.


## WI-003A — Draft zone registry and publication boundary

AI3D now separates the geographic tile (L5 parent is `earth/pz/L5/0/21`) from a candidate playable region (existing SpaceNova region ID `sol:surface:earth:arrival_site`). Select Continental Gateway and click **Register development zone** to create a sparse authoring record at `outputs/unreal/Earth/zones/continental_gateway.json`. Registration is explicit, idempotent and does not compile, validate, publish or grant player access. It records the local east/up/south metre frame, the 45°, -110° anchor, candidate x/z bounds [-8000,8000], imported planetary terrain revision and settlement layout digest. The 16km square is a candidate footprint, not the whole geographic tile, and may later be subdivided. A changed parent tile, terrain revision or layout digest reports a stale record without overwriting it. This draft check does not hash the entire regional scene; authoritative compiled input manifests and asset digests belong to the later compiler. Source data remain untouched. Existing Earth imports do not require migration or reimport. Current adapter is Gateway-only.

The editor continues to open undeveloped terrain and registered drafts for authoring. Do not confuse editor preview with player admission. Future states are compiled, validated and published; publishing requires a trusted build/validation pipeline and explicit deployment. No publish action exists yet. EQG compilation, revision activation, player restore, cross-zone streaming and production access are not part of this change. SpaceNova's separate `bushman77/zone-publication-v1` branch contains an opt-in staging gate that denies entry to all zones while its release registry is empty; do not enable on the live server.

Native regression: `cargo test --manifest-path apps/studio/src-tauri/Cargo.toml planetary_draft_registry`. Build and verify the UI and real local assets before advancing.


## WI-003B — World editor menu organization

The flat planetary control panel has been replaced by a compact menu bar. **World** contains the content filter and zone/settlement selectors; **View** contains perspective, wireframe, fit, focus and globe-detail retry; **Layers** contains regional terrain/buildings/vegetation visibility; **Zone** contains draft registration and publication status; **Sources** contains technical geographic navigation and local package selection; **Info** contains full status, tile identifiers, content counts, terrain statistics and regional warnings. The main toolbar retains Back to Worlds, contextual selection/perspective, Open selected zone and Return to globe. The menu bar retains a visible local publication indicator. A thin footer displays current operation status, errors and a direct scene-warning link. Popovers overlay the viewport instead of consuming its vertical space; only one is open at a time, with outside-click, Escape and focus-away dismissal. Ordinary HTML form controls retain native keyboard behavior. All existing commands and rendering behavior are retained. Menus live in their own presentation module and stylesheet. No data migration, compiler, publication or server behavior change is included. Verify native webview menu placement and keyboard/focus behavior on Linux and Windows.


## WI-004A — Static world scene export

Open a geographic zone or reconstructed regional scene, then choose **Export → Format → Scope → Export**. GLB (recommended) and embedded JSON glTF include the currently loaded static mesh geometry, supported glTF materials, embedded textures, instancing and local coordinate metadata. OBJ and binary STL are geometry-only; instances are expanded and no material library or metadata sidecar is written. All outputs use metres, including geographic meshes converted from the editor's kilometre units. Complete scene includes the loaded terrain, buildings and vegetation regardless of the editor's layer toggles; Visible layers uses the toggles; Terrain only excludes buildings and vegetation. Both regional and settlement perspectives export the same 16km region, not a camera crop. The coarse geographic perspective exports only its base terrain. The globe itself is not exportable here. Skinned/morph meshes and sheared glTF transforms are rejected rather than silently altered. Animation, gameplay collision, NPCs and dynamic door states are not exported. Texture dimensions are limited to 2048; tree impostors remain impostors. Limits: 2 million triangles, 25,000 instances, 128 MiB output. Native Save As validates basic file structure and never overwrites existing files. Cancellation writes nothing. No changes to source data or publication status. Check asset licenses before redistribution. EQG is explicitly listed as pending: the existing native Python writer is single-material terrain-only and does not yet build validated full settlement releases. Native save and real-scene export/import testing are required.


## WI-004B — Native regional EQG compilation

**Export → EQG → Complete scene** now constructs a native EQG archive from the loaded static environment, without Blender, Wine, EQGZI or Python at runtime. Visible layers and Terrain only also work. The native Rust implementation uses the same EQGT v2 / EQGZ v1 / PFS layouts as the earlier single-material Python writer. All mesh transforms and material groups are applied; indexed triangle meshes are combined into one terrain payload, instance matrices are expanded, mirrored winding is corrected, double-sided surfaces are emitted in both directions, and shared diffuse PNG payloads are deduplicated by SHA-256. EQG uses Z-up east/north/up metre coordinates (x, -z, y), not the older provisional Blender-to-EQ scale. The compiler bakes diffuse tint/opacity into PNGs (up to 1024 pixels per side), assigns opaque, chroma or alpha shader references, and sets the passability bit for instanced/alpha geometry. Separate alpha maps, animated meshes and invalid input are rejected. PBR normal/roughness/metallic/emission, vertex colours, texture wrap/clamp differences, dynamic doors, authored gameplay collision, NPCs and spawns are not preserved; the texture and shader appearance must be checked in the destination reader. The native backend checks source counts, finite vertices, indices, flags, PNG dimensions/decode, PFS filename CRCs, nonoverlapping entry ranges, decompression and round-trip content before saving. Output filenames must start with a lowercase letter and contain only lowercase ASCII letters, numbers and underscores (max 32 before .eqg); the archive's .ter/.zon names match the selected filename. No overwrite, no publication or status promotion. No metadata sidecar or production zone admission receipt is written. The archive contains static preview geometry, not a full EverQuest-compatible or SpaceNova-playable release. Real EQ Sage/SpaceNova reader testing, collision/spawn validation and publishing remain separate. Limits: 128 MiB source packet, 2 million triangles, 25,000 instances, 512 materials. Source data and old CLI exporters are unchanged. Run the existing Studio tests and inspect the resulting archive with the existing Python inspection command if desired.


### Gateway recovery — original AI3D pack discovery

The World Editor now prefers the original workspace package at `outputs/architecture/game_packs/continental_gateway_game_v1`, with the previous SpaceNova staged package as a fallback when the original directory is absent. Sources → Locate settlement assets accepts either format. The original `pack.json` is converted to the existing preview manifest in memory, using the original SHA-256 layout digest, six near-detail GLBs and infrastructure GLB. Original asset sizes and SHA-256 hashes are checked; no flattened copies, source changes, or new Earth import are needed. A corrupt original pack reports an error rather than silently substituting staged geometry. Regional DEM and optional environment data still come from the existing SunRacer checkout; a fully independent portable regional snapshot and generalized persistent catalogue are future work. Registration remains explicit and distinct from discovery. Existing exported EQGs are untouched.


## M01–M04 (first increment): AI3D-owned regional source data

In the Earth globe, choose **Sources → Import regional sources into AI3D**. The migration requires the existing original AI3D Gateway game pack and the five generated regional data files in the local SunRacer checkout. It copies the files into `outputs/unreal/Earth/regions/continental_gateway/sources/` and writes `receipt.json` alongside that directory. The receipt records exact SHA-256/size inventory, the imported planetary revision and original pack layout digest. All five files must pass their existing parsers and semantic checks (including client/server DEM parity, WorldCover and texture checks) before the complete staged directory is renamed into place. An existing managed directory is never overwritten; errors preserve source files. Once present, the managed source directory is used exclusively for regional reconstruction and the original AI3D pack is required. Missing/changed managed files or changed pack digest fail closed. The prior SunRacer read-only preview path is transitional and applies only if the managed directory does not yet exist. The original game pack remains shared in `outputs/architecture/game_packs`; no duplicate model copies are made. The existing Earth world root is retained deliberately so archive/restore and imported terrain remain compatible. This is not yet the proposed permanent `worlds/sol/earth` relocation.

After import, close/reopen Earth, then open Gateway and export a new EQG. To verify independence, run Studio with the SunRacer checkout temporarily unavailable (rename only when no other process is using it; restore afterward). Do not delete any source directories. Original NOAA/Copernicus/WorldCover downloads, original full-resolution art caches, remaining legacy construction/collision scripts, portable world layout, editable placements, runtime metadata and SpaceNova EQG-only cutover remain separate migration steps. No live server changes.


## Import a local AI3D terrain atlas

In **Worlds**, select **+ Import terrain atlas** and choose the atlas JSON.
Use **+ Import planet** for the separate planetary workflow. The atlas importer
uses Studio's configured Python interpreter and the standard library.

- Select a regular or sparse AI3D heightfield atlas manifest
  (`ai3d.heightfield-atlas-grid.v1` or `ai3d.heightfield-atlas-sparse-grid.v1`).
  Its BGRA tile files must be alongside the manifest. Use a separate folder
  per atlas, as the folder name determines the imported world's name.
- For existing scene geometry, place its matching `ai3d.world-preview-pages.v1`
  index in `index.json` beside the manifest, with `pages/` and `meshes/`.
  Studio checks page references but cannot determine whether the scene aligns
  geographically with the terrain. Without an index it imports only terrain.
- Expect a local copy in `outputs/unreal/atlas-<folder>/`. Studio checks
  component borders, records elevation bounds and tile hashes, and reports
  neighboring edges that differ by more than one height increment. It preserves
  source heights and sparse tile offsets. The thumbnail shows the first tile.
  An existing destination is never intentionally replaced.
- Select **Open world** to inspect the result. Check **World archive** first
  for worlds previously removed through Studio. Archive restoration keeps the
  original name and any matching viewer profile.

This import accepts prepared atlases. The separate **Import World** flow scans
local Steam installations and indexes readable mounted Unreal map packages;
it does not reconstruct a complete playable world from a selected package.
Neither import restores external visibility masks, point-of-interest indices
or separate spatial reports.

Run the importer regression suite from the repository root with
`python3 -m unittest discover -s tests -p 'test_import_world_library.py' -v`.
