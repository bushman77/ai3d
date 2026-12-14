# Static spacecraft component import

Imported skinned meshes are converted to static meshes in their loaded pose before cloning for spacecraft assembly. Baked vertex positions include the loaded morph and skin transforms, normals are recomputed, tangents and skin attributes removed, and geometry, materials and local hierarchy are retained for preview. Source files are not modified. Animated accessories are not supported by this static preview path; future animated components need explicit skeleton-aware instancing.

Generated preview GLBs are re-imported with GLTFLoader before they are submitted for atomic storage. A failed re-import must not overwrite the last preview. This is a loader compatibility check, not full glTF conformance or collision certification. Test using the approved Prop_Fan_Small component on both engines, and verify a successful re-import and visible attachments.
