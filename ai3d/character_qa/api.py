"""Public entry points shared by the CLI, the Studio commands and the pipeline.

Studio and the terminal must never diverge, so both go through
:func:`inspect_character` and :func:`repair_character` and nothing else.
"""

from __future__ import annotations

import time
from pathlib import Path

from ai3d.character_qa import checks as checks_mod
from ai3d.character_qa import repair as repair_mod
from ai3d.character_qa import revisions as revisions_mod
from ai3d.character_qa.anatomy import AnatomyError, analyse
from ai3d.character_qa.glb import Glb, GlbError, digest
from ai3d.character_qa.report import FAIL, NEEDS_REVIEW, PASS, Report
from ai3d.character_qa.subject import classify

# Companion files a repaired revision needs so Studio can open it like the
# original run. Intentionally excludes the source images and the job state.
CARRY = ("06_game.glb", "character_design.json", "prompt.txt")


def inspect_character(path, config=None, kind="inspection"):
    """Inspect one GLB and return a finished :class:`Report`."""
    path = Path(path)
    report = Report(kind=kind, subject={
        "path": str(path), "bytes": path.stat().st_size if path.is_file() else None,
        "sha256": digest(path) if path.is_file() else None})
    try:
        glb = Glb.load(path)
    except GlbError as exc:
        report.add(checks_mod.Check(
            "glb.structure.container", "export", "Readable GLB container",
            severity="critical", status=FAIL, finding=str(exc),
            action="Check the file is a binary glTF 2.0 asset."))
        return report
    subject = classify(glb)
    report.record_source("subject", path, report.subject["sha256"])
    checks_mod.run_all(subject, report, config)
    return report


def _score(report):
    """Rank a candidate: fewer blockers first, then more passes."""
    counts = report.counts()
    return (len(report.blocking()), -counts[PASS], counts[NEEDS_REVIEW])


def repair_character(path, config=None, *, destination=None, dry_run=False,
                     carry_from=None, max_attempts=None):
    """Inspect, repair and publish a new revision.

    Returns a dict with the before/after reports, the published path and every
    attempt that was made. The source file is never modified.
    """
    path = Path(path)
    settings = dict(checks_mod.DEFAULTS)
    settings.update(config or {})
    attempts = int(max_attempts if max_attempts is not None
                   else settings["max_repair_attempts"])

    before = inspect_character(path, settings, kind="repair-before")
    source_dir = Path(carry_from) if carry_from else path.parent
    result = {"source": str(path), "before": before, "after": None,
              "published": None, "attempts": [], "applied": False,
              "limitations": []}

    if not before.blocking():
        result["limitations"].append(
            "Nothing blocking was found, so no revision was published.")
        return result

    best = None
    best_report = before
    for attempt in range(1, max(attempts, 1) + 1):
        started = time.time()
        try:
            glb = Glb.load(path)
            subject = classify(glb)
            if not subject.supported:
                result["limitations"].append(
                    "Rig repair needs a single skinned Mixamo-named humanoid. "
                    + " ".join(subject.reasons))
                break
            anat = analyse(subject.positions(), subject.triangles())
        except (GlbError, AnatomyError, ValueError) as exc:
            result["attempts"].append({"attempt": attempt, "status": "failed",
                                       "detail": str(exc)})
            break

        # Each attempt smooths a little more before giving up; more than this
        # starts flattening the deliberate transitions at the shoulder.
        tuned = dict(settings)
        tuned["smoothing_rounds"] = settings["smoothing_rounds"] + 2 * (attempt - 1)
        actions = repair_mod.repair_rig(subject, anat, before, tuned)

        candidate = glb.serialize()
        probe = Report(kind="repair-candidate")
        probe_subject = classify(Glb.parse(candidate, path))
        checks_mod.run_all(probe_subject, probe, settings)
        entry = {"attempt": attempt, "status": "evaluated",
                 "smoothing_rounds": tuned["smoothing_rounds"],
                 "verdict": probe.verdict(),
                 "counts": probe.counts(),
                 "blocking": [c.id for c in probe.blocking()],
                 "elapsed_ms": int((time.time() - started) * 1000),
                 "rig_actions": actions["actions"]}
        result["attempts"].append(entry)

        if best is None or _score(probe) < _score(best_report):
            best, best_report = candidate, probe
        if not probe.blocking():
            break
        if attempt > 1 and _score(probe) >= _score(best_report):
            entry["status"] = "no_improvement"
            break

    if best is None:
        result["limitations"].append("No repaired candidate was produced.")
        return result

    # Keep the best validated candidate even when something still blocks, so a
    # reviewer can compare it; the gate below decides whether it is releasable.
    result["after"] = best_report
    improved = _score(best_report) < _score(before)
    result["improved"] = improved
    if not improved:
        result["limitations"].append(
            "The repair did not improve on the original, so the original is "
            "retained and no revision was published.")
        return result

    if dry_run:
        result["limitations"].append("Dry run: no revision was written.")
        return result

    home = source_dir
    target = Path(destination) if destination else revisions_mod.next_revision(home)
    with revisions_mod.Staging(home) as staging:
        out = Path(staging.path) / path.name
        out.write_bytes(best)
        # Re-read what was actually written rather than trusting the buffer.
        verify = inspect_character(out, settings, kind="repair-after")
        if _score(verify) > _score(best_report):
            result["limitations"].append(
                "The written file scored worse than the in-memory candidate; "
                "nothing was published.")
            return result
        result["after"] = verify
        carried = revisions_mod.carry_forward(source_dir, staging.path, CARRY)
        report_path = Path(staging.path) / revisions_mod.REPORT_FILE
        verify.write(report_path)
        provenance = revisions_mod.provenance_for(
            path, {path.name: out}, before.as_dict()["summary"],
            verify.as_dict()["summary"],
            [a for entry in result["attempts"]
             for a in entry.get("rig_actions", [])], settings)
        provenance["carried_forward"] = carried
        published = staging.publish(target, provenance)
    result["published"] = str(published)
    result["applied"] = True
    result["gate"] = verify.gate()
    return result
