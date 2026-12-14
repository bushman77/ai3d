# OPT-006A/B — runtime artifact identity and currency

`runtimeManifest.ts` describes the artifact that was actually validated, not the
design that was intended. Its purpose is to make a stale preview detectable, so
publication can be bound to the bytes in hand.

## Manifest

Schema `ai3d.spacecraft_runtime_manifest.v1` records project, design and runtime
model IDs, a revision, the generation time, the GLB's SHA-256 and byte length, a
digest of the design, the sorted source dependencies with their kit digests, the
authoring and runtime costs, the runtime budget, the optimization profile
identity, the validation results (GLB re-import, runtime budget state, spatial
confirmed/unresolved/benign counts) and the recorded authorization assertion.

The design digest uses a key-sorted serialization, so reordering fields does not
look like a change. A revision advances only when the GLB bytes actually differ:
regenerating an unchanged design does not inflate the history.

Authorization is carried as what it is — the user's recorded assertion of
redistribution permission for the source kits. It is not a licence verification,
and the manifest says so in its own text.

## Currency and publishability

`evaluateCurrency` separates two questions. *Current* asks whether the stored
artifact still corresponds to the design and its sources: a changed design, a
changed or missing source kit, a newly added dependency, or a size or checksum
mismatch in the stored file each make it stale. *Publishable* additionally
requires that the validated artifact had no confirmed interference and, under a
strict runtime budget, satisfied it.

A missing manifest is never publishable. An unknown schema is never publishable.
A missing Web Crypto digest raises rather than passing silently: without an
identity there is nothing to bind validation to.

## Remaining step — persistence

The manifest is composed and evaluated in TypeScript and is fully covered by
tests, but it is **not yet written to disk**. Persisting it beside the preview
needs a small addition to `spacecraft_store_preview` in
`apps/studio/src-tauri/src/spacecraft.rs`, following the same atomic
temp-file-then-persist pattern the preview itself uses, plus a command to read
it back.

That Rust was deliberately not written in this pass: the development environment
used here has no `libwebkit2gtk-4.1-dev`, so the Tauri crate cannot be compiled
or tested, and the project's rule is that a milestone is not finished with
unverified code. Until persistence lands, currency cannot survive an application
restart.

## Tests

`node --test tests/spatialAssembly.test.mjs` — 87 tests. Thirteen cover stable
serialization, manifest composition, refusal of an empty artifact, revision
behaviour, unconfigured runtime budgets, and each currency and publishability
rule above.

No installed-GUI verification has been performed.

## OPT-006C — install-side enforcement

`ai3d install-ship` now binds the install to the validated artifact.

When a manifest sits beside the preview it is enforced: an unreadable file or an
unrecognised schema is refused, the preview's SHA-256 must match the recorded
`glb_sha256`, any confirmed interference in the validated artifact blocks the
install, and a strict runtime budget recorded as unsatisfied blocks it too. An
unconfigured runtime budget installs with a note that sizes are informational.

Because Studio does not yet write the manifest, its absence warns rather than
blocks. That keeps the existing install path working while the guarantee is
incomplete, and the warning says plainly that validation and staleness were not
confirmed.

A byte-identical asset is not copied again. Every install records the asset's
identity in `.ai3d-install.json` beside the GLB — runtime ID, design and project
IDs, SHA-256, byte length, the manifest revision and whether validation was
confirmed — written atomically so other entries survive. A corrupt receipt is
replaced rather than being fatal.

**Closed on the consuming side.** SpaceNova now reads the receipt and verifies
the bytes it holds before parsing them. An asset renders only when the receipt
parses under `ai3d.install_receipt.v1`, carries an own entry for that filename
whose `runtime_id` matches the model being installed, and whose recorded
`bytes` and `sha256` both match the fetched asset; otherwise the procedural hull
stays and the reason is logged. The game reports the `validated` flag rather
than enforcing it, matching the decision above to warn while Studio does not
write the manifest. See SpaceNova `e078e40` and its
`docs/SPACECRAFT_ASSET_VERIFICATION.md`.

Two constraints that side established are worth honouring here. An installed
spacecraft asset must stay a single self-contained GLB: the game parses it with
an empty base path so that a verified file cannot pull unverified `.bin` or
texture files behind the check. And a GLB committed without its receipt entry
will be refused on every other checkout, which is the intended failure rather
than a bug to work around.

Install tests: `python3 -m unittest tests.test_ship_install` — 22 tests covering
manifest absence, match, checksum mismatch, confirmed interference, unsatisfied
strict budget, unknown schema, unreadable manifest, identical-reinstall skip,
and receipt preservation and recovery.
