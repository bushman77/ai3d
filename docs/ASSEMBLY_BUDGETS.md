# GA-004 — assembly performance budgets

Each project-owned spacecraft design now persists an editable budget: triangles 30,000, unique materials 24, unique textures 16, source texture estimate 128 MiB, warn mode by default. Old designs deserialize with defaults. Strict mode rejects preview generation before GLB export/storage if any measured threshold is exceeded or texture dimensions cannot be estimated; warn mode reports findings without altering geometry. Existing previews are preserved on errors. No automatic simplification.

The reusable assemblyBudget.ts measures the complete assembled scene, counting replicated and instanced triangles and deduplicating material/texture objects by identity. Texture estimate is RGBA8-equivalent including generated mips, before exporter resizing, not actual GPU allocation. Compressed/cube/volume or unknown dimensions are unresolved. Counts represent loaded scene resources, not renderer-specific draw calls or precise runtime VRAM. Preview reports and GLB extras include the measured cost and budget. Qwen receives persisted budgets, an estimated native triangle reserve, existing indexed imported costs including replication and remaining additive allowance; unindexed costs are explicitly unknown. Exact enforcement of these accounting metrics occurs in the Studio generator, not the Tauri storage command or runtime/publishing pipeline. Project-wide default inheritance and other workspace integrations remain future work. Run npm run test:spatial, npm run build, and save/regenerate a design in warn and strict mode.

## OPT-004B — authoring and runtime budget presentation

The preview report is now two sections. **Authoring resource budget** measures the
high-resolution source assembly before GLB texture resizing. **Runtime resource
budget** measures the validated, re-imported GLB, and reports its file size,
optimization profile status and re-import validation result.

Severity follows the configured mode, not the bare fact that a measurement is
above a limit: green when every measured limit is satisfied, amber for a
non-blocking warn-mode overage or unverifiable texture memory, red for a strict
violation or a validation failure, neutral when no runtime budget is configured.
A warn-mode authoring overage is therefore no longer presented as an error; a
high-resolution source assembly may legitimately exceed the authoring budget
while the optimized runtime artifact satisfies its own.

Progress bars previously clamped the fill to the limit, so 128/128 and 256/128
rendered identically. Each metric now also reports the ratio as a percentage and
marks an exceeded limit explicitly.

Both figures remain RGBA8-equivalent estimates. Neither is measured GPU
allocation, and strict runtime enforcement continues to evaluate the exported
GLB rather than projected optimization savings.

Verified: `npx tsc --noEmit`, `npm run build`, `node --test tests/spatialAssembly.test.mjs`
(52 tests), `python3 -m unittest discover -s tests` (312 tests). Installed-GUI
verification of the rendered panels has NOT been performed.
