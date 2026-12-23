# AI3D

**Local-first tools for creating, inspecting and exporting 3D game content.**

AI3D brings together AI-assisted character generation, modular architecture,
large-world geometry inspection and game asset conversion. **AI3D Studio** is
the desktop interface under development for managing these workflows, models,
local hardware and dependencies in one place.

The project began as an image-to-game-ready-character pipeline tuned for a
6 GB GPU. That workflow remains available; Studio extends the project rather
than replacing its command-line tools.

> **Development status:** AI3D Studio is a development application, not a
> production-ready, fully self-configuring 3D editor. Linux and Windows x64
> development installers are supported by the build manager. Native Windows
> validation and workflow integration are ongoing.

## Project management (PM-001)

Studio's Projects page now lists explicitly created game projects rather than discovered pipeline outputs. Projects have a stable ID, configurable storage parent, a local `project.json`, active-project selection and metadata-only assignments. Unassigned outputs are reviewed separately. Existing character and world processing remains workspace-wide until project-aware routing is implemented. See [Project Manager](docs/PROJECT_MANAGER.md). Local build and UI acceptance are pending for PM-001.

## Workspaces and pipelines

| Area | Capabilities |
| --- | --- |
| Characters | Image-to-3D generation, multi-view references, background removal, mesh reduction, texture projection and baking, Mixamo-named rigs and animation clips |
| Architecture | Import GLB/glTF kits, assemble buildings from blueprints, create building families, settlement layouts and near/far game asset packs |
| Worlds | Inspect authorized Unreal terrain and static geometry, register landscape tiles and placement data, explore spatially streamed world-page libraries in a local browser viewer |
| Asset library | Browse recognized local assets and project outputs with saved images or sampled geometry previews |
| Export center | Inspect GLB assets and work with supported EQEmulator EQG/PFS export pipelines |

Architecture and world tools use supplied geometry and recorded transforms.
They do not require a language model simply to inspect or assemble existing
assets. Collision, material fidelity, placement, coordinate calibration and
game integration require validation for the intended workflow.

## Industrial Equipment (IE-001)

The project-scoped Industrial Equipment workspace authors local machine blockouts with collision envelopes, interaction anchors and GLB preview manifests. See [Industrial Equipment designer](docs/INDUSTRIAL_EQUIPMENT.md). Save a design and choose Export GLB + metadata to write a standalone asset to any selected directory. No game installation, world commissioning or publication is implied.

## AI3D Studio

Studio uses Tauri 2, Rust and a TypeScript/Vite frontend.

- **Visual project browser:** discover recognized outputs, filter by workspace,
  display existing screenshots, generate bounded geometry/layout previews where
  supported, and choose custom project screenshots.
- **World viewer:** launch the existing local terrain viewer for a world library
  with a matching viewer profile, embedded in Studio's central workspace.
- **Hardware and storage:** inspect CPU, RAM, graphics adapters, driver evidence
  and disk capacity; save resource-planning preferences.
- **Dependency Manager:** discover installed tools, configure executable paths,
  select preferred installation destinations, inspect Python environments and
  install supported missing wheel packages after confirmation.
- **Compute backends:** check Vulkan, CUDA and HIP initialization and device
  enumeration; query SYCL and installed llama.cpp device lists where supported.
- **Inference providers:** discover local llama.cpp, Ollama, LM Studio and
  other OpenAI-compatible server endpoints; view reported models and choose
  a persistent default provider. Detect reported model capabilities and residency
  without inference where the provider exposes metadata, and optionally run
  a confirmed text or embedding smoke test.
- **Model Hub:** browse Hugging Face, inspect pinned model revisions, download
  selected files, register existing weights or server models, assign capabilities,
  and override expected pipeline model locations on any drive.

Existing software and models can be selected rather than downloaded again.
Inference provider, compute backend, model and capability are separate concepts.

### Repair a duplicated face on a generated character

Check the same angle in `05_painted.glb` and `06_game.glb`. If the painted
character has one face and the game mesh has two, run this from the repo
root with the character's output folder name.

```bash
python3 -m ai3d.repair_character earth_shuttle_attendant_v1
```

This uses Blender on CPU with the existing 05, 06 and 07 GLBs and
`02_hd_cutout_front.png`. Open the new `outputs/earth_shuttle_attendant_v1_repaired/07_rigged.glb`
in Studio. Repeated repairs create numbered folders. The original folder,
rig, weights and clips are preserved. The repair replaces the embedded
base colour with a PNG, so file size may increase. It does not recreate
a Blender project or fix malformed geometry.

- Use `--source original` for the original `02_cutout.png` if the HD redraw
  changed the face. Use `--source paint` to restore the lower-detail painted face.
- For sharper ears, first check a full-body transparent side cutout visually.
  If the nose points to the right edge and only one eye is visible, add
  `--profile outputs/earth_shuttle_attendant_v1/02_hd_cutout_right.png`.
  This mirrors that strip onto both sides. Skip it for asymmetric hair or gear.
- Set `--blender /path/to/blender` for a custom installation.

New bakes use a separate fit across the brow for front detail. Side and
rear pictures still contribute to the outfit. Inspect the face close-ups
from each angle in the report before using the rig in a game.

### Implementation boundaries

Studio's inventory and configuration interfaces are ahead of its job execution
integration.

- Universal inference routing and GUI-driven pipeline execution are not yet
  connected. Provider/model assignments are saved preferences.
- Manual model and executable overrides do not automatically change existing
  CLI pipeline profiles.
- General runtime installation, automatic environment creation and safe upgrades
  of installed workspace source are pending. Selected Python packages can be
  repaired inside an existing virtual environment.
- Device enumeration and file presence do not prove successful inference.
- Generated previews may be sampled points or layout footprints rather than
  textured scene renders. The embedded GLB viewer supports orbit, zoom and
  animation playback; authoring controls and full EQG scene rendering are pending.

## Install AI3D Studio

| Platform | Development installer |
| --- | --- |
| Linux x64 (Debian/Ubuntu family) | `ai3d-studio-linux-x64.deb` |
| Linux x64 | `ai3d-studio-linux-x64.AppImage` |
| Windows x64 | `ai3d-studio-windows-x64.exe` |

Obtain a tested installer from the maintainer or build one from source.
The build manager does not automatically publish GitHub Releases.

**End users do not need to clone AI3D or install Node.js or Rust to launch an
installed Studio package.** The installer includes allowlisted first-party
pipeline source and configuration. First launch provisions a writable local
workspace or retains an existing valid checkout.

Python, Blender, inference engines, model weights and third-party processing
environments remain separate workflow dependencies. GPU and OS requirements
vary by runtime and model. Development installers may be unsigned. Later
installers do not yet migrate existing workspace source automatically.

Linux Debian package (from its downloaded directory):

```bash
sudo apt install ./ai3d-studio-linux-x64.deb
```

For Windows, close Studio if running and run the setup executable. For
AppImage, make the file executable and launch it.

### First steps

1. Open **Settings → General** and confirm the workspace.
2. Review **Hardware**, **Storage**, **Dependencies** and **Compute backends**.
3. Locate existing software with the file browser; install supported missing
   Python packages where required.
4. Choose a default **Inference provider** if using a language/vision server.
5. In **Model Hub**, locate or register the appropriate models.
6. Open an existing project in the relevant workspace.

See the [Studio guide and development history](apps/studio/README.md).

## Build and test from source

For developers:

```bash
git clone https://github.com/bushman77/ai3d.git
cd ai3d
python3 scripts/ai3d-build.py
```

On Windows use `python scripts/ai3d-build.py`. Building requires Git, Python,
Node.js, Rust and native Tauri development prerequisites. See the
[Studio development guide](apps/studio/README.md#linux-development).

| Menu | Action |
| --- | --- |
| 1 | Test Studio (Python, TypeScript/Vite and Rust) |
| 2 | Build Linux .deb and AppImage |
| 3 | Request a native Windows .exe build on GitHub Actions |
| 4 | Download the Windows installer for the current commit |
| 5 | Build status |
| 6 | Build installers on the current native OS |

GitHub Windows build requests require authenticated GitHub CLI, permission
to run Actions and a clean local `main` synchronized with origin. The manager
dispatches the installer workflow directly on `main`, with an expected commit
SHA; no build-request branches are created. If main changes before dispatch,
the workflow refuses to build the wrong revision. Installers are written
under `dist/studio/<commit>/` with an integrity manifest. Artifacts are
commit-specific; do not confuse a previous successful build with the latest
source. CI artifacts expire after 14 days.

Run Studio regression tests directly:

```bash
python3 scripts/ai3d-build.py test
```

Run the broader Python pipeline tests:

```bash
python3 -m unittest discover -s tests -v
```

## Workflow documentation

- [Character generation, textures and rigs](docs/CHARACTERS.md)
- [Architecture, building families and settlements](docs/ARCHITECTURE.md)
- [Unreal interchange, terrain and world streaming](docs/UNREAL_INTERCHANGE.md)
- [EQEmulator export and archive tools](docs/EQEMU.md)
- [Studio setup and milestone history](apps/studio/README.md)
- [Dependencies and external runtimes](DEPENDENCIES.md)
- [Legacy character workflow](legacy/README.md)

The original character CLI remains available:

```bash
python3 -m ai3d generate --name my_character --image /path/to/reference.png --dry-run
python3 -m ai3d --help
```

## Repository layout

| Path | Purpose |
| --- | --- |
| `apps/studio/` | Desktop application and native integration |
| `ai3d/` | Core CLI, geometry, architecture, Blender and export tools |
| `pipelines/`, `backends/` | Character processing and runtime adapters |
| `tools/unreal/` | Unreal interchange, terrain inspection and local world viewer |
| `config/` | Pipeline settings and hardware-oriented profiles |
| `scripts/` | Build and development automation |
| `examples/` | Example workflow inputs and blueprints |
| `docs/` | Workflow guides |
| `tests/` | Automated regression tests |
| `outputs/` | Local generated project data (not redistributed) |

## Development priorities

- Complete managed runtime installation and safe workspace updates.
- Connect inference providers and model locations to actual processing jobs.
- Validate Windows/Linux runtime behavior, GPU capabilities and model compatibility.
- Extend the shared embedded project workspace with editing tools, full export rendering and textured previews.
- Improve native world export fidelity, coordinate calibration and game integration.

## Asset and model rights

Use only assets and models that you own or have permission to process and
redistribute. Third-party assets, extracted game data, downloaded weights
and generated local worlds are not included in Studio installers. An
authorization flag records the user's assertion of permission; it does not
verify licensing. Respect each upstream model, runtime and asset license.


### Install a Studio spacecraft preview into SpaceNova

Generate and save a spacecraft preview in Studio, then pass its saved design
JSON (the matching `<design-id>.preview.glb` must be beside it):

```bash
python3 -m ai3d install-ship /path/to/spacecraft/scout.json --sunracer ~/SpaceNova
```

The runtime ID becomes the GLB filename under
`apps/spacenova_web/priv/static/images/game/ship/` (legacy `sunracer_web`
checkouts also work). The installer rejects malformed or oversized previews
(max 2,407,112 bytes, the largest existing station GLB at integration time).
To opt in, add the printed entry to `SHIP_MODEL_ASSETS` in the game's
`assets/js/game/ship_model_assets.mjs` and rebuild/reload the client. The
procedural model remains the fallback. The installer does not edit the game
registry or commit any assets; the printed Git staging hint is for later.
