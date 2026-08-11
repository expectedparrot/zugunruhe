from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CONTRACT_VERSION = "1.0"
SAFETY = [
    "Live survey navigation may persist partial responses or submit a final page; inspection requires explicit user approval.",
    "A capped capture, failed path, or manifest with traversal_complete=false is not a completed migration.",
    "Review wording, options, validation, routing, embedded data, randomization, quotas, and termination behavior before publication.",
    "Preview is distinct from publication; publication is externally visible and requires explicit user approval.",
    "Preserve the source manifest, screenshots, HTML, route evidence, EDSL source, styling artifacts, and audit report as provenance.",
]

DOCS: dict[str, dict[str, Any]] = {
    "workflow": {
        "title": "Migration workflow",
        "summary": "Inspect, migrate, style, report, review, then hand the EDSL Survey to downstream testing.",
        "stages": ["inspect", "migrate", "style", "report", "review", "handoff"],
    },
    "safety": {"title": "Safety boundaries", "summary": "Rules that agents must preserve.", "rules": SAFETY},
    "artifacts": {
        "title": "Artifact contract",
        "summary": "Durable evidence produced by a migration.",
        "artifacts": ["manifest.json", "page screenshots and HTML", "edsl/survey_spec.json", "edsl/survey.py", "edsl/humanize.json", "edsl/humanize.css", "edsl/theme.json", "edsl/survey-report.html", ".zugunruhe/preview-verification.json", ".zugunruhe/humanize-preview-audit.png"],
    },
    "review": {
        "title": "Review readiness",
        "summary": "A human or supervising agent records review without Zugunruhe publishing anything.",
        "schema": {"type": "object", "required": ["approved", "reviewed_at", "checks"], "properties": {"approved": {"const": True}, "reviewed_at": {"type": "string", "format": "date-time"}, "checks": {"type": "array", "items": {"type": "string"}}}},
        "example": {"approved": True, "reviewed_at": "2026-08-10T12:00:00Z", "checks": ["wording", "options", "validation", "routing", "embedded_data", "randomization", "quotas", "termination"]},
    },
}


def relative(root: Path, path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path.resolve())


def read_manifest(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def state_for(root: Path) -> dict[str, Any]:
    root = root.resolve()
    manifest_path = root / "manifest.json"
    manifest = read_manifest(manifest_path)
    edsl = root / "edsl"
    review_path = root / ".zugunruhe" / "review.json"
    review = read_manifest(review_path)
    required_checks = set(DOCS["review"]["example"]["checks"])
    review_valid = bool(
        review
        and review.get("approved") is True
        and isinstance(review.get("reviewed_at"), str)
        and required_checks.issubset(set(review.get("checks", [])))
    )
    failed_paths = list((manifest or {}).get("failed_paths", []))
    limits = (manifest or {}).get("diagnostic_limits", {})
    capture_complete = bool(
        manifest
        and manifest.get("traversal_complete") is True
        and not failed_paths
        and limits.get("max_pages") is None
        and limits.get("max_branches") is None
    )
    artifacts = {
        "manifest": relative(root, manifest_path) if manifest else None,
        "survey_spec": relative(root, edsl / "survey_spec.json") if (edsl / "survey_spec.json").exists() else None,
        "survey_source": relative(root, edsl / "survey.py") if (edsl / "survey.py").exists() else None,
        "humanize_schema": relative(root, edsl / "humanize.json") if (edsl / "humanize.json").exists() else None,
        "humanize_css": relative(root, edsl / "humanize.css") if (edsl / "humanize.css").exists() else None,
        "theme": relative(root, edsl / "theme.json") if (edsl / "theme.json").exists() else None,
        "report": relative(root, edsl / "survey-report.html") if (edsl / "survey-report.html").exists() else None,
        "review": relative(root, review_path) if review else None,
    }
    blockers = []
    if manifest and not capture_complete:
        blockers.append({"code": "INCOMPLETE_CAPTURE", "message": "The capture is capped, has failed paths, or traversal_complete is false."})
    if review and not review_valid:
        blockers.append({"code": "INVALID_REVIEW", "message": "The review record is incomplete; use the schema from `zugunruhe agent docs show review`."})
    return {"project_root": str(root), "capture_complete": capture_complete, "failed_path_count": len(failed_paths), "diagnostic_limits": limits, "artifacts": artifacts, "review_approved": review_valid, "blockers": blockers}


def action(action_id: str, stage: str, root: Path, argv: list[str], reason: str, *, mutates: bool, remote: bool = False, approval: bool = False, inputs: list[str] | None = None, outputs: list[str] | None = None, warnings: list[str] | None = None, schema: dict[str, Any] | None = None, example: dict[str, Any] | None = None) -> dict[str, Any]:
    result = {"id": action_id, "stage": stage, "cwd": [str(root.resolve())], "argv": argv, "mutates_local_state": mutates, "external_side_effect": remote, "requires_user_approval": approval, "reason": reason, "input_artifacts": inputs or [], "resulting_artifacts": outputs or [], "safety_warnings": warnings or []}
    if schema is not None:
        result["schema"] = schema
    if example is not None:
        result["example"] = example
    return result


def recommendation(root: Path) -> dict[str, Any]:
    state = state_for(root)
    artifacts = state["artifacts"]
    alternatives: list[dict[str, Any]] = []
    terminal = False
    if not artifacts["manifest"]:
        recommended = action("inspect_source", "inspect", root, ["zugunruhe", "inspect", "SURVEY_URL", "--output", str(root.resolve())], "No source capture exists.", mutates=True, remote=True, approval=True, outputs=["manifest.json", "page screenshots and HTML", "route evidence"], warnings=[SAFETY[0]])
    elif not state["capture_complete"]:
        recommended = action("repair_capture", "inspect", root, ["zugunruhe", "inspect", "SURVEY_URL", "--output", str(root.resolve())], "The existing capture cannot be represented as complete.", mutates=True, remote=True, approval=True, inputs=["manifest.json"], outputs=["complete manifest.json"], warnings=[SAFETY[0], SAFETY[1]])
        alternatives.append(action("audit_incomplete_capture", "inspect", root, ["zugunruhe", "agent", "status", "-C", str(root.resolve())], "Inspect blockers without mutating state.", mutates=False, inputs=["manifest.json"]))
    elif not artifacts["survey_spec"] or not artifacts["survey_source"]:
        recommended = action("migrate_to_edsl", "migrate", root, ["zugunruhe", "migrate", str(root / "manifest.json"), "--output", str(root / "edsl")], "The complete capture has not been converted to EDSL.", mutates=True, inputs=["manifest.json"], outputs=["edsl/survey_spec.json", "edsl/survey.py", "edsl/persona_spec.json", "edsl/personas.py"])
    elif not all(artifacts[name] for name in ("humanize_schema", "humanize_css", "theme")):
        recommended = action("generate_style", "style", root, ["zugunruhe", "style", str(root / "manifest.json"), "--output", str(root / "edsl")], "The EDSL draft has no Humanize styling artifacts.", mutates=True, inputs=["manifest.json"], outputs=["edsl/humanize.json", "edsl/humanize.css", "edsl/theme.json"])
    elif not artifacts["report"]:
        recommended = action("build_audit_report", "report", root, ["zugunruhe", "report", str(root / "manifest.json"), str(root / "edsl" / "survey_spec.json"), "--output", str(root / "edsl" / "survey-report.html")], "The migration needs an auditable source-versus-draft report.", mutates=True, inputs=["manifest.json", "edsl/survey_spec.json"], outputs=["edsl/survey-report.html"])
    elif not state["review_approved"]:
        review_doc = DOCS["review"]
        recommended = action("review_migration", "review", root, [], "Human review is required before publication or downstream testing.", mutates=True, approval=True, inputs=["manifest.json", "edsl/survey_spec.json", "edsl/survey-report.html"], outputs=[".zugunruhe/review.json"], warnings=[SAFETY[2], SAFETY[3]], schema=review_doc["schema"], example=review_doc["example"])
    else:
        recommended = action("handoff_edsl_survey", "handoff", root, [], "Migration and review are complete; downstream survey testing owns the next workflow.", mutates=False, inputs=[artifacts["survey_source"]], warnings=["Zugunruhe does not perform downstream survey testing or publish automatically."])
        terminal = True
    return {"terminal": terminal, "state": state, "recommended_action": recommended, "alternative_actions": alternatives[:3]}


def history_path(root: Path) -> Path:
    return root.resolve() / ".zugunruhe" / "history.jsonl"


def append_history(root: Path, command: str, artifacts: dict[str, Any]) -> None:
    path = history_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {"schema_version": CONTRACT_VERSION, "recorded_at": datetime.now(timezone.utc).isoformat(), "command": command, "artifacts": artifacts}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, sort_keys=True) + "\n")


def read_history(root: Path) -> list[dict[str, Any]]:
    path = history_path(root)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
