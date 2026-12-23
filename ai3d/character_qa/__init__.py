"""CPU-only inspection and repair for AI3D characters.

Nothing in this package imports bpy, torch or any GPU runtime. ``numpy`` is the
only third-party dependency and it is imported lazily by the modules that need
it, so Studio's control process can import :mod:`ai3d.character_qa.report`
without pulling in array code.

The public entry points are :func:`ai3d.character_qa.api.inspect_character` and
:func:`ai3d.character_qa.api.repair_character`.
"""

VERSION = "1.0.0"
REPORT_VERSION = 1

__all__ = ["VERSION", "REPORT_VERSION"]
