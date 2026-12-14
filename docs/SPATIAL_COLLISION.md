# GA-003 — static assembly interference diagnostics

spatialCollision.ts provides reusable, bounded AABB broad phase and triangle BVH narrow phase for imported components and host structures. It distinguishes strict transverse surface crossings, bounds overlaps without detected crossing, checks unavailable/over budget, and negative requested clearance. Contact with zero positive bounding overlap is not treated as penetration. The report includes component, counterpart, source, intended host flag and bounding overlap dimensions. Spacecraft compares imported replacements and additive attachments to native structures and each other; native-to-native joins are deliberately outside scope. Reports are displayed after preview generation and included in GLB extras. No automatic geometry changes or export rejection due to findings.

Limits: up to 30k triangles per mesh group, 150k total extracted triangles, 250k BVH node/triangle checks per preview. Static loaded geometry only. Coplanar overlap, exact tangency, containment, zero-thickness mesh cases and volume/penetration depth are not certified. AABB overlaps without transverse crossings remain unresolved, not confirmed collisions. Bounding overlap is not penetration depth. Meshes are not required to be closed or manifold. No runtime physics collision mesh is generated. Run npm run test:spatial and npm run build, then regenerate SunRacer and inspect diagnostics.

## OPT-005A — interference classification

Findings now carry two independent fields. `kind` states what the geometry
shows; `relation` states who the counterpart is. Conflating them was what made a
conservative bounding overlap read as a collision.

`kind` is one of `surface_crossing` (confirmed transverse crossing),
`containment` (confirmed by ray parity), `coplanar` (parallel faces within
epsilon that overlap once projected into their shared plane), `negative_clearance`,
`mounting_contact` (bounding overlap at the intended host with nothing confirmed),
`benign_proximity` (under 2% of the smaller part's bounding volume, nothing
confirmed), `unresolved` (geometry does not establish whether this is
interference) or `unchecked` (search budget exhausted).

`relation` is `attachment_host`, `attachment_attachment` or
`attachment_structure`. Mounting to a host never excuses a confirmed transverse
crossing: that pair is still reported as confirmed, with the detail saying so.

The report counts `confirmed`, `benign` and `unresolved` separately, and each
finding records `overlap_fraction`, the overlap as a share of the smaller
participant's bounding volume.

Preserved uncertainty is deliberate. Coplanar detection and ray-parity
containment both return null when the search budget is exhausted, and
containment requires agreement across sampled points; a disagreeing sample
stays `unresolved` rather than being resolved either way. Open and non-manifold
meshes cannot be decided by parity and are not claimed to be. Existing bounds
remain: 30k triangles per mesh group, 150k extracted, 250k checks per preview.
No geometry is moved or changed.

Verified: `npx tsc --noEmit`, `npm run build`,
`node --test tests/spatialAssembly.test.mjs` (57 tests, up from 52; six new
cases cover containment, coplanar overlap, benign proximity, mounting contact,
attachment-to-attachment relation, and a crossing at an intended host),
`python3 -m unittest discover -s tests` (312). Installed-GUI verification of the
rendered diagnostics panel has NOT been performed.
