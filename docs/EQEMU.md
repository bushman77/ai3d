# EQEmulator zone pipeline (EQ-002A)

This first milestone wraps the original two-triangle checkerboard experiment.
It requires Python 3.12, and for compilation, Wine and an extracted EQGZI
release. No Blender or AI models are required. The tested manual installation
was EQGZI release v1.9.3 (executable reports v1.9.2) with Wine 9.0.

From the AI3D repository:

    python3 -m ai3d eqemu generate --zone ai3d_test --width 100 --length 100
    python3 -m ai3d eqemu inspect outputs/eqemu/ai3d_test/ai3d_test.eqg --zone ai3d_test

The compiler directory defaults to ~/opt/eqemu-tools/eqgzi. Override with
--compiler or AI3D_EQGZI. Use --source-only to generate original OBJ, MTL,
PNG and material definitions without Wine. Dimensions are EQ coordinate
units, not calibrated metres. Outputs are local under outputs/eqemu/<zone>/;
existing outputs are never intentionally overwritten. Use a new zone or
--output-root to repeat a run.

The compiler adapter copies the installed tool into a temporary workspace
and does not overwrite its cache or out folders. Compilation checks both
the success message and the PFS archive contents, including filenames,
decompression, CRCs of filenames, TER/ZON signatures and PNG signature.
This is structural validation, not a complete semantic EQG decoder.

    python3 -m unittest discover -s tests -p test_eqemu.py -v

The tests use synthetic archive entries and do not require Wine. Client
rendering, server map and navigation, Blender scene conversion, coordinate
calibration and licensed asset integration are separate milestones.
