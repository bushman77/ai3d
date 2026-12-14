# OPT-005C — deterministic interference correction

`interferenceCorrection.ts` proposes placement changes for a confirmed
interference finding. It proposes only: nothing is applied, no geometry is
changed, and no component is deleted or replaced.

## What it will and will not change

The solver adjusts an attachment's mounting offset, its normal clearance, its
yaw about the mounting normal, or — last — its anchor. It never changes
`size_fraction` or `mirror`. That is deliberate on both counts: size is what
keeps the texture inventory, and therefore a saved optimization profile, valid
across a correction, and mirror is what preserves symmetry. A correction that
resolved a crossing by shrinking a part would hide the collision rather than
fix it, which the milestone explicitly forbids.

## Candidate order

Candidates are grouped by how far they depart from the author's intent and
ordered nearest-first within each group: slide along the mounting surface,
then lift away from it, then yaw, then move to a different mount. Offsets come
from the same grid `nearbyMountOffsets` uses, so a correction can only land on
a placement ordinary generation already accepts.

## Acceptance

A candidate is accepted only if the realised assembly is valid, reduces
confirmed interference, introduces no new unresolved findings, and — when the
component had contact with its intended host to begin with — still has it. A
correction cannot fix a crossing by floating the part off the ship. The search
stops at the first candidate that leaves nothing confirmed; otherwise the best
improvement found is reported with `resolved: false` and its remaining
confirmed count, never presented as a fix.

The search is bounded by `maxCandidates` (48 by default) and is deterministic:
identical input yields an identical proposal.

Geometric evaluation is injected rather than imported, so the solver is pure
and the ranking is unit-testable without a scene. The binding to real surface
placement and interference re-checking arrives with the OPT-005B viewport
workflow; until then this module has no caller in Studio.

## Tests

`node --test tests/spatialAssembly.test.mjs` — 70 tests, 13 of them covering
candidate ordering, size/mirror preservation, smallest-sufficient offset,
refusal to float a part off its host, refusal to introduce new ambiguity,
invalid and throwing evaluations, partial improvement reporting, the candidate
bound, determinism and the deviation metric.

No installed-GUI verification has been performed for this milestone.

## OPT-005B — interference inspection workflow

Each diagnostics finding now carries an **Inspect** action, and a confirmed
finding on an additive attachment also carries **Propose correction**.

Inspect selects the finding and, via `componentIndexFromName`, selects the
owning attachment in the viewport, so the existing GA-005 selection highlights
the part under review. Selecting again clears it. The attachment's stored
placement and its intended host are shown in the proposal panel.

**Not yet implemented:** automatic camera framing of the affected area. Inspect
highlights the attachment through the existing selection mechanism; the user
still orbits to it. This is stated rather than claimed because no installed-GUI
verification has been performed for this milestone.

Propose correction runs the real-geometry solver, bounded to 12 candidates
because each candidate is a full re-assembly. Unchanged attachments stay pinned
where the author put them. Only confirmed findings on additive attachments are
eligible: replacement slots have generator-owned placement, and unresolved
overlaps need review rather than movement.

## OPT-005D — AI handoff

The proposal panel reports the affected component, its intended host, the
original and proposed placement, the adjustment and its deviation, before and
after interference counts, the number of candidates evaluated, and the resource
budget and optimization profile implications. Because the solver never changes
size or mirror, both are normally reported as unaffected.

**Apply** writes the placement to the design and regenerates the preview.
As with GA-005's viewport edits the two writes are not transactional: if
regeneration fails, the saved placement stands and the previous preview is
preserved, and the error says so. **Discard** changes nothing.

**Send to AI assistant** copies the confirmed findings, and the deterministic
proposal when one exists, into the existing refinement request. The local model
can only return a proposal that still passes the ordinary catalogue, layout,
surface, collision and budget validation and still needs explicit approval. A
placement is never accepted because the model asserts it is valid.

## Tests

`node --test tests/spatialAssembly.test.mjs` — 74 tests. Added since OPT-005C:
finding-name to component-index mapping including refusal of replacement slots,
async/sync ranking parity, async rejection of a failed assembly, and the async
candidate ceiling.

Studio build and typecheck are clean. No installed-GUI verification has been
performed for the inspection workflow, the proposal panel or Apply.
