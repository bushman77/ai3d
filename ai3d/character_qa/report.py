"""Versioned, machine-readable character QA report.

Imports nothing heavier than the standard library so Studio's control process
can read and summarise a report without loading array code.

Status vocabulary, used consistently by every check:

``pass``          the check ran and the asset met the threshold
``warning``       the check ran, the asset is usable, something is off
``fail``          the check ran and the asset violates a hard requirement
``unavailable``   the check could not run (missing input, missing runtime)
``needs_review``  the check cannot be decided mechanically; a human must look

``unavailable`` never counts as a pass. :func:`Report.gate` treats it as
blocking for checks marked ``required``.
"""

from __future__ import annotations

import json
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

from ai3d.character_qa import REPORT_VERSION, VERSION

PASS = "pass"
WARNING = "warning"
FAIL = "fail"
UNAVAILABLE = "unavailable"
NEEDS_REVIEW = "needs_review"
STATUSES = (PASS, WARNING, FAIL, UNAVAILABLE, NEEDS_REVIEW)

CRITICAL = "critical"
MAJOR = "major"
MINOR = "minor"
INFO = "info"
SEVERITIES = (CRITICAL, MAJOR, MINOR, INFO)


class Check:
    """One finding with a stable identity and its measured evidence."""

    __slots__ = ("id", "stage", "title", "severity", "status", "finding",
                 "measured", "thresholds", "regions", "evidence", "action",
                 "repair", "required", "elapsed_ms")

    def __init__(self, check_id, stage, title, *, severity=MAJOR, status=UNAVAILABLE,
                 finding="", measured=None, thresholds=None, regions=None,
                 evidence=None, action="", repair=None, required=True,
                 elapsed_ms=None):
        if status not in STATUSES:
            raise ValueError(f"Unknown check status {status!r}")
        if severity not in SEVERITIES:
            raise ValueError(f"Unknown check severity {severity!r}")
        self.id = check_id
        self.stage = stage
        self.title = title
        self.severity = severity
        self.status = status
        self.finding = finding
        self.measured = dict(measured or {})
        self.thresholds = dict(thresholds or {})
        self.regions = list(regions or [])
        self.evidence = list(evidence or [])
        self.action = action
        self.repair = dict(repair or {})
        self.required = bool(required)
        self.elapsed_ms = elapsed_ms

    @property
    def blocking(self):
        if self.status == FAIL:
            return self.severity in (CRITICAL, MAJOR)
        if self.status == UNAVAILABLE:
            return self.required and self.severity in (CRITICAL, MAJOR)
        return False

    def as_dict(self):
        return {
            "id": self.id, "stage": self.stage, "title": self.title,
            "severity": self.severity, "status": self.status,
            "finding": self.finding, "measured": self.measured,
            "thresholds": self.thresholds, "regions": self.regions,
            "evidence": self.evidence, "action": self.action,
            "repair": self.repair, "required": self.required,
            "blocking": self.blocking, "elapsed_ms": self.elapsed_ms,
        }


def tool_versions():
    versions = {"ai3d_character_qa": VERSION,
                "python": platform.python_version(),
                "platform": platform.platform()}
    try:
        import numpy
        versions["numpy"] = numpy.__version__
    except Exception:                                    # pragma: no cover
        versions["numpy"] = "unavailable"
    return versions


class Report:
    """Collects checks plus the provenance needed to trust and resume them."""

    def __init__(self, subject=None, config=None, kind="inspection"):
        self.report_version = REPORT_VERSION
        self.kind = kind
        self.started = time.time()
        self.subject = dict(subject or {})
        self.config = dict(config or {})
        self.tool = tool_versions()
        self.checks = []
        self.attempts = []
        self.sources = {}
        self.outputs = {}
        self.notes = []
        self.gallery = []

    # ------------------------------------------------------------- building

    def add(self, check):
        self.checks.append(check)
        return check

    def note(self, text):
        self.notes.append(text)

    def record_source(self, label, path, sha256=None, **extra):
        entry = {"path": str(path), "sha256": sha256}
        entry.update(extra)
        self.sources[label] = entry

    def record_output(self, label, path, sha256=None, **extra):
        entry = {"path": str(path), "sha256": sha256}
        entry.update(extra)
        self.outputs[label] = entry

    def record_attempt(self, name, *, status, detail="", metrics=None, elapsed_ms=None):
        self.attempts.append({"attempt": name, "status": status, "detail": detail,
                              "metrics": dict(metrics or {}),
                              "elapsed_ms": elapsed_ms})

    def find(self, check_id):
        return next((c for c in self.checks if c.id == check_id), None)

    # -------------------------------------------------------------- reading

    def counts(self):
        tally = {status: 0 for status in STATUSES}
        for check in self.checks:
            tally[check.status] += 1
        return tally

    def blocking(self):
        return [c for c in self.checks if c.blocking]

    def gate(self):
        """Return (ok, reasons). ``ok`` is False when anything blocks release."""
        blockers = self.blocking()
        return not blockers, [f"{c.id}: {c.finding or c.title}" for c in blockers]

    def verdict(self):
        if self.blocking():
            return FAIL
        if any(c.status == NEEDS_REVIEW for c in self.checks):
            return NEEDS_REVIEW
        if any(c.status in (WARNING, UNAVAILABLE) for c in self.checks):
            return WARNING
        return PASS

    def as_dict(self):
        return {
            "report_version": self.report_version,
            "kind": self.kind,
            "generated": int(self.started),
            "elapsed_ms": int((time.time() - self.started) * 1000),
            "tool": self.tool,
            "subject": self.subject,
            "config": self.config,
            "sources": self.sources,
            "outputs": self.outputs,
            "attempts": self.attempts,
            "summary": {"verdict": self.verdict(), "counts": self.counts(),
                        "blocking": [c.id for c in self.blocking()]},
            "checks": [c.as_dict() for c in self.checks],
            "gallery": self.gallery,
            "notes": self.notes,
        }

    def write(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".qa-report-", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(self.as_dict(), out, indent=2, sort_keys=False)
                out.write("\n")
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
        return path

    # ---------------------------------------------------------- presentation

    def text_summary(self, verbose=False):
        icon = {PASS: "ok  ", WARNING: "warn", FAIL: "FAIL",
                UNAVAILABLE: "n/a ", NEEDS_REVIEW: "look"}
        lines = [f"AI3D character QA {VERSION} · report v{self.report_version} · {self.kind}"]
        if self.subject.get("path"):
            lines.append(f"subject: {self.subject['path']}")
        order = {FAIL: 0, NEEDS_REVIEW: 1, UNAVAILABLE: 2, WARNING: 3, PASS: 4}
        for check in sorted(self.checks, key=lambda c: (order[c.status], c.id)):
            if not verbose and check.status == PASS:
                continue
            lines.append(f"  [{icon[check.status]}] {check.id} · {check.title}")
            if check.finding:
                lines.append(f"            {check.finding}")
            if check.action and check.status not in (PASS,):
                lines.append(f"            → {check.action}")
        tally = self.counts()
        lines.append("summary: " + " · ".join(
            f"{k}={tally[k]}" for k in STATUSES if tally[k]))
        lines.append(f"verdict: {self.verdict()}")
        return "\n".join(lines)


def load(path):
    """Read a report written by :meth:`Report.write`, rejecting future versions."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    version = data.get("report_version")
    if version != REPORT_VERSION:
        raise ValueError(
            f"Report version {version} is not readable by character_qa {VERSION} "
            f"(expected {REPORT_VERSION})")
    return data
