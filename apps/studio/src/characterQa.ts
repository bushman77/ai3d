import {invoke} from "@tauri-apps/api/core";

// The report shape is the contract in ai3d/character_qa/report.py. Keep the
// version in step with REPORT_VERSION there; an older Studio must say so
// rather than silently misreading a newer report.
export const REPORT_VERSION = 1;

type Status = "pass" | "warning" | "fail" | "unavailable" | "needs_review";
type Severity = "critical" | "major" | "minor" | "info";

export type QaCheck = {
  id: string; stage: string; title: string; severity: Severity; status: Status;
  finding: string; measured: Record<string, unknown>;
  thresholds: Record<string, unknown>; regions: string[]; evidence: unknown[];
  action: string; repair: Record<string, unknown>; required: boolean;
  blocking: boolean; elapsed_ms: number | null;
};
export type QaReport = {
  report_version: number; kind: string; generated: number; elapsed_ms: number;
  tool: Record<string, string>; subject: Record<string, unknown>;
  summary: {verdict: Status; counts: Record<Status, number>; blocking: string[]};
  checks: QaCheck[]; notes: string[];
};
type Revision = {
  name: string; path: string; modified: number;
  provenance?: {after?: {verdict?: string; blocking?: string[]}; kind?: string};
};

type State = {
  name: string;
  file: string;
  report: QaReport | null;
  revisions: Revision[];
  busy: "" | "inspect" | "repair";
  message: string;
  error: string;
  open: boolean;
  expanded: Set<string>;
};

const state: State = {
  name: "", file: "07_rigged.glb", report: null, revisions: [], busy: "",
  message: "", error: "", open: false, expanded: new Set(),
};

const esc = (v: unknown) => String(v ?? "").replace(/[&<>"']/g, c =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"} as Record<string, string>)[c]);

// Plain language for the grading words, so the panel reads as findings rather
// than as a status vocabulary the person has to learn.
const STATUS_LABEL: Record<Status, string> = {
  pass: "Looks right",
  warning: "Worth a look",
  fail: "Needs fixing",
  unavailable: "Could not check",
  needs_review: "Needs your eyes",
};
const VERDICT_LABEL: Record<Status, string> = {
  pass: "No problems found",
  warning: "Usable, with points to review",
  fail: "Problems that need fixing",
  unavailable: "Not enough information to judge",
  needs_review: "Needs a human decision",
};
const ORDER: Status[] = ["fail", "needs_review", "unavailable", "warning", "pass"];

export function qaTarget() {
  return {name: state.name, file: state.file};
}

export function resetQa() {
  state.name = "";
  state.report = null;
  state.revisions = [];
  state.busy = "";
  state.message = "";
  state.error = "";
  state.open = false;
  state.expanded.clear();
}

export function qaBusy() {
  return state.busy !== "";
}

function number(value: unknown): string {
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/0+$/, "");
  }
  if (Array.isArray(value)) return value.map(number).join(", ");
  if (value && typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${number(v)}`).join(" · ");
  }
  return String(value);
}

function evidence(check: QaCheck) {
  const rows: string[] = [];
  const measured = Object.entries(check.measured).filter(([, v]) =>
    v !== null && v !== undefined && !(Array.isArray(v) && !v.length));
  if (measured.length) {
    rows.push('<dl class="qa-measured">' + measured.slice(0, 14).map(([k, v]) =>
      `<dt>${esc(k.replace(/_/g, " "))}</dt><dd>${esc(number(v))}</dd>`).join("") + "</dl>");
  }
  const limits = Object.entries(check.thresholds);
  if (limits.length) {
    rows.push('<p class="qa-threshold">Judged against ' + limits.map(([k, v]) =>
      `${esc(k.replace(/_/g, " "))} ${esc(number(v))}`).join(", ") + "</p>");
  }
  if (check.regions.length) {
    rows.push('<p class="qa-regions">Affects ' + check.regions.map(esc).join(", ") + "</p>");
  }
  return rows.join("");
}

function checkRow(check: QaCheck) {
  const open = state.expanded.has(check.id);
  return `<li class="qa-check qa-${check.status}${check.blocking ? " qa-blocking" : ""}">
    <button type="button" class="qa-check-head" data-qa-expand="${esc(check.id)}"
      aria-expanded="${open}">
      <span class="qa-badge">${esc(STATUS_LABEL[check.status])}</span>
      <span class="qa-title">${esc(check.title)}</span>
      <span class="qa-id">${esc(check.id)}</span>
    </button>
    ${check.finding ? `<p class="qa-finding">${esc(check.finding)}</p>` : ""}
    ${check.action && check.status !== "pass"
      ? `<p class="qa-action">What fixes it: ${esc(check.action)}</p>` : ""}
    ${open ? `<div class="qa-evidence">${evidence(check)}</div>` : ""}
  </li>`;
}

function revisionRows() {
  if (!state.revisions.length) return "";
  return `<div class="qa-revisions"><h3>Repaired revisions</h3><ul>` +
    state.revisions.map(r => {
      const after = r.provenance?.after;
      const blocking = after?.blocking ?? [];
      return `<li><strong>${esc(r.name)}</strong>
        <span>${esc(after?.verdict ? VERDICT_LABEL[after.verdict as Status] ?? after.verdict : "no report")}</span>
        ${blocking.length ? `<small>still failing: ${blocking.map(esc).join(", ")}</small>` : ""}
        <button type="button" data-qa-open-revision="${esc(r.name)}">Inspect this revision</button>
      </li>`;
    }).join("") + "</ul></div>";
}

export function qaPanel(name: string, available: boolean) {
  if (!available) return "";
  const mine = state.name === name;
  const report = mine ? state.report : null;
  const counts = report?.summary.counts;
  const verdict = report?.summary.verdict;
  const busy = state.busy !== "";
  const stale = report && report.report_version !== REPORT_VERSION;

  return `<section class="panel character-qa" data-qa-panel>
    <div class="qa-head">
      <h2>Character inspection</h2>
      <div class="actions">
        <button type="button" data-qa-action="inspect" ${busy ? "disabled" : ""}>
          ${state.busy === "inspect" ? "Inspecting…" : "Inspect character"}</button>
        <button type="button" class="primary" data-qa-action="repair"
          ${busy || !report || !report.summary.blocking.length ? "disabled" : ""}>
          ${state.busy === "repair" ? "Repairing…" : "Repair character"}</button>
        ${busy ? '<button type="button" data-qa-action="cancel">Cancel</button>' : ""}
      </div>
    </div>
    <p class="qa-subject">Showing <span class="path">${esc(name)}/${esc(state.file)}</span></p>
    ${stale ? `<p class="qa-error">This report was written by a newer version of the
      inspector (format ${esc(report!.report_version)}; this Studio reads
      ${REPORT_VERSION}). Update Studio to read it.</p>` : ""}
    ${state.error ? `<p class="qa-error" role="alert">${esc(state.error)}</p>` : ""}
    ${state.message ? `<p role="status">${esc(state.message)}</p>` : ""}
    ${report && !stale ? `
      <p class="qa-verdict qa-${verdict}"><strong>${esc(VERDICT_LABEL[verdict as Status])}</strong>
        <span>${ORDER.filter(s => counts && counts[s]).map(s =>
          `${counts![s]} ${STATUS_LABEL[s].toLowerCase()}`).join(" · ")}</span></p>
      <ul class="qa-checks">${[...report.checks]
        .sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)
          || a.id.localeCompare(b.id))
        .map(checkRow).join("")}</ul>
      <p class="muted">Checked with ${esc(report.tool.ai3d_character_qa)} ·
        numpy ${esc(report.tool.numpy)} · no Blender or GPU required.</p>
    ` : report ? "" : '<p class="muted">Inspection reads the exported character and reports what is wrong with its UVs, skeleton, weights and animation. It changes nothing.</p>'}
    ${revisionRows()}
  </section>`;
}

async function refreshRevisions(name: string) {
  try {
    const result = await invoke<{revisions: Revision[]}>("character_qa_revisions", {name});
    state.revisions = Array.isArray(result.revisions) ? result.revisions : [];
  } catch {
    state.revisions = [];
  }
}

export async function runQa(action: "inspect" | "repair" | "cancel", name: string,
                            file: string, render: () => void) {
  if (action === "cancel") {
    try {
      await invoke("character_qa_cancel");
      state.message = "Cancelled.";
    } catch (error) {
      state.error = error instanceof Error ? error.message : String(error);
    }
    state.busy = "";
    render();
    return;
  }
  state.name = name;
  state.file = file;
  state.busy = action;
  state.error = "";
  state.message = action === "inspect"
    ? "Reading the character and measuring its geometry, UVs, skeleton and clips…"
    : "Repairing a copy and validating it before anything is published…";
  render();
  try {
    if (action === "inspect") {
      const result = await invoke<{report: QaReport; file: string}>(
        "character_qa_inspect", {name, file});
      state.report = result.report;
      state.message = "";
    } else {
      const result = await invoke<{
        published: string | null; applied: boolean; limitations: string[];
        after: QaReport | null;
      }>("character_qa_repair", {name, file});
      state.report = result.after ?? state.report;
      const notes = (result.limitations ?? []).join(" ");
      state.message = result.published
        ? `Published ${result.published}. The original is unchanged.` +
          (result.after?.summary.blocking.length
            ? ` This revision still fails ${result.after.summary.blocking.join(", ")}, so it is an improvement rather than a finished character.`
            : "")
        : `No revision was published. ${notes}`;
    }
    await refreshRevisions(name);
  } catch (error) {
    state.error = error instanceof Error ? error.message : String(error);
  } finally {
    state.busy = "";
    render();
  }
}

export function toggleQaCheck(id: string) {
  if (state.expanded.has(id)) state.expanded.delete(id);
  else state.expanded.add(id);
}

export function setQaFile(file: string) {
  state.file = file;
}
