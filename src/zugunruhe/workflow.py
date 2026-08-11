from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Sequence

from playwright.async_api import Error as PlaywrightError

from .cli import inspect_main
from .agent_contract import CONTRACT_VERSION, DOCS, SAFETY, append_history, read_history, recommendation, relative, state_for
from .edsl_export import export
from .report import render
from .styling import write_style_artifacts
from .visual_audit import valid_verification, verify_preview


def emit(command: str, data: dict[str, Any], next_steps: list[str] | None = None, warnings: list[str] | None = None) -> None:
    print(json.dumps({
        "schema_version": CONTRACT_VERSION,
        "command": command,
        "status": "ok",
        "data": data,
        "warnings": warnings or [],
        "errors": [],
        "next_steps": next_steps or [],
    }, indent=2))


def project_state(directory: Path) -> dict[str, Any]:
    manifest = directory / "manifest.json"
    edsl_dir = directory / "edsl"
    spec = edsl_dir / "survey_spec.json"
    report = edsl_dir / "survey-report.html"
    return {
        "directory": str(directory.resolve()),
        "manifest": str(manifest.resolve()) if manifest.exists() else None,
        "survey_spec": str(spec.resolve()) if spec.exists() else None,
        "survey_py": str((edsl_dir / "survey.py").resolve()) if (edsl_dir / "survey.py").exists() else None,
        "persona_spec": str((edsl_dir / "persona_spec.json").resolve()) if (edsl_dir / "persona_spec.json").exists() else None,
        "report": str(report.resolve()) if report.exists() else None,
        "humanize_schema": str((edsl_dir / "humanize.json").resolve()) if (edsl_dir / "humanize.json").exists() else None,
    }


def next_steps(state: dict[str, Any]) -> list[str]:
    directory = state["directory"]
    if not state["manifest"]:
        return [f"zugunruhe inspect SURVEY_URL --output {directory}"]
    if not state["survey_spec"]:
        return [f"zugunruhe migrate {state['manifest']} --output {directory}/edsl"]
    if not state["humanize_schema"]:
        return [f"zugunruhe style {state['manifest']} --output {directory}/edsl"]
    if not state["report"]:
        return [f"zugunruhe report {state['manifest']} {state['survey_spec']} --output {directory}/edsl/survey-report.html"]
    return [
        f"Review {state['survey_spec']} and {state['report']} for extraction and routing errors.",
        f"Import build_survey from {directory}/edsl/survey.py, then run it with EDSL / Expected Parrot.",
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zugunruhe",
        description="Agent-focused migration of Qualtrics and SurveyMonkey surveys to EDSL.",
    )
    parser.add_argument("--version", action="version", version="zugunruhe 0.1.0")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("guide", help="Return the migration workflow and agent safety guidance")
    nxt = sub.add_parser("next", help="Inspect artifacts and return the next migration action")
    nxt.add_argument("-C", "--directory", type=Path, default=Path("zugunruhe-output"))
    sub.add_parser("doctor", help="Report local capabilities without mutating state")

    agent = sub.add_parser("agent", help="Machine-readable workflow control surface")
    agent_sub = agent.add_subparsers(dest="agent_command", required=True)
    agent_sub.add_parser("guide", help="Return canonical workflow and safety guidance")
    for name in ("next", "status", "history"):
        command = agent_sub.add_parser(name, help=f"Return agent {name} information")
        command.add_argument("-C", "--directory", type=Path, default=Path("zugunruhe-output"))
    docs = agent_sub.add_parser("docs", help="Browse canonical agent documentation")
    docs_sub = docs.add_subparsers(dest="docs_command", required=True)
    docs_sub.add_parser("list", help="List documentation topics")
    show = docs_sub.add_parser("show", help="Show one documentation topic")
    show.add_argument("topic", choices=sorted(DOCS))

    inspect = sub.add_parser("inspect", help="Traverse and capture a Qualtrics or SurveyMonkey survey")
    inspect.add_argument("url")
    inspect.add_argument("-o", "--output", default="zugunruhe-output")
    inspect.add_argument("--max-pages", type=int, default=None, help="Optional diagnostic cap; omitted means no page limit")
    inspect.add_argument("--max-branches", type=int, default=None, help="Optional diagnostic cap; omitted means exhaustive answer probing")
    inspect.add_argument("--timeout", type=int, default=60_000)
    inspect.add_argument("--path-retries", type=int, default=3)
    inspect.add_argument("--headed", action="store_true")

    migrate = sub.add_parser("migrate", help="Generate an EDSL Survey and synthetic AgentList source")
    migrate.add_argument("manifest", type=Path)
    migrate.add_argument("-o", "--output", type=Path)
    migrate.add_argument("--personas", type=int, default=12)

    report = sub.add_parser("report", help="Render an auditable migration report")
    report.add_argument("manifest", type=Path)
    report.add_argument("survey_spec", type=Path)
    report.add_argument("-o", "--output", type=Path)

    style = sub.add_parser("style", help="Translate captured computed styles into Humanize CSS")
    style.add_argument("manifest", type=Path)
    style.add_argument("-o", "--output", type=Path)

    preview = sub.add_parser("preview", help="Create an Expected Parrot Humanize preview")
    preview.add_argument("--survey", required=True, type=Path)
    preview.add_argument("--schema", required=True, type=Path)
    preview.add_argument("--manifest", type=Path, help="Source manifest used for provenance binding")

    publish = sub.add_parser("publish", help="Publish the styled survey with EDSL Humanize")
    publish.add_argument("--survey", required=True, type=Path)
    publish.add_argument("--schema", required=True, type=Path)
    publish.add_argument("--name", required=True)
    publish.add_argument("--allow-unverified-preview", action="store_true", help="Publish despite a missing, failed, or stale preview audit")

    patch_css = sub.add_parser("patch-css", help="Patch CSS on an existing Humanize survey")
    patch_css.add_argument("human_survey_uuid")
    patch_css.add_argument("--file", required=True, type=Path)
    return parser


def run_ep(arguments: list[str]) -> dict[str, Any]:
    executable = shutil.which("ep")
    if executable is None:
        raise RuntimeError("The EDSL CLI `ep` is not installed or is not on PATH.")
    completed = subprocess.run([executable, *arguments], text=True, capture_output=True)
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip() or "EDSL returned no JSON output") from error
    if completed.returncode != 0 or payload.get("status") == "error":
        detail = payload.get("error", {})
        raise RuntimeError(detail.get("message") or completed.stderr.strip() or "EDSL Humanize command failed")
    return payload.get("data", payload)


def _main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        emit("zugunruhe doctor", {"capabilities": {"playwright_python": bool(importlib.util.find_spec("playwright")), "playwright_browser": "not_checked", "edsl_cli": shutil.which("ep"), "publishing_authentication": "not_checked"}, "mutated": False}, warnings=["Browser installation and Expected Parrot authentication are checked only when their commands run."])
        return 0
    if args.command == "agent":
        command = args.agent_command
        if command == "guide":
            emit("zugunruhe agent guide", {"contract_version": CONTRACT_VERSION, "purpose": "Migrate Qualtrics and SurveyMonkey instruments to EDSL with auditable provenance.", "workflow": DOCS["workflow"], "safety": SAFETY})
        elif command == "next":
            emit("zugunruhe agent next", recommendation(args.directory))
        elif command == "status":
            emit("zugunruhe agent status", state_for(args.directory))
        elif command == "history":
            root = args.directory.resolve()
            emit("zugunruhe agent history", {"project_root": str(root), "events": read_history(root)})
        elif args.docs_command == "list":
            emit("zugunruhe agent docs list", {"topics": [{"topic": topic, "title": entry["title"], "summary": entry["summary"]} for topic, entry in sorted(DOCS.items())]})
        else:
            emit("zugunruhe agent docs show", {"topic": args.topic, "document": DOCS[args.topic]})
        return 0
    if args.command == "guide":
        emit("zugunruhe guide", {"alias_for": "zugunruhe agent guide", "contract_version": CONTRACT_VERSION, "workflow": DOCS["workflow"], "safety": SAFETY}, ["zugunruhe agent next -C zugunruhe-output"])
        return 0
    if args.command == "next":
        emit("zugunruhe next", {"alias_for": "zugunruhe agent next", **recommendation(args.directory)})
        return 0
    if args.command == "inspect":
        forwarded = [args.url, "--output", args.output, "--timeout", str(args.timeout), "--path-retries", str(args.path_retries)]
        if args.max_branches is not None:
            forwarded.extend(["--max-branches", str(args.max_branches)])
        if args.max_pages is not None:
            forwarded.extend(["--max-pages", str(args.max_pages)])
        if args.headed:
            forwarded.append("--headed")
        manifest = inspect_main(forwarded)
        append_history(manifest.parent, "zugunruhe inspect", {"manifest": "manifest.json"})
        emit("zugunruhe inspect", {"manifest": str(manifest)}, [f"zugunruhe migrate {manifest} --output {manifest.parent / 'edsl'}"])
        return 0
    if args.command == "migrate":
        output = args.output or args.manifest.parent / "edsl"
        export(args.manifest, output, args.personas)
        append_history(args.manifest.parent, "zugunruhe migrate", {"survey_spec": relative(args.manifest.parent, output / "survey_spec.json"), "survey_source": relative(args.manifest.parent, output / "survey.py")})
        emit("zugunruhe migrate", {
            "manifest": str(args.manifest.resolve()),
            "output": str(output.resolve()),
            "survey_spec": str((output / "survey_spec.json").resolve()),
            "survey_py": str((output / "survey.py").resolve()),
            "persona_spec": str((output / "persona_spec.json").resolve()),
            "personas_py": str((output / "personas.py").resolve()),
        }, [f"zugunruhe style {args.manifest} --output {output}"])
        return 0
    if args.command == "style":
        output = args.output or args.manifest.parent / "edsl"
        artifacts = write_style_artifacts(args.manifest, output)
        append_history(args.manifest.parent, "zugunruhe style", {name: relative(args.manifest.parent, Path(path)) for name, path in artifacts.items()})
        emit("zugunruhe style", artifacts, [
            f"ep humanize schema validate --survey SURVEY.ep --schema {artifacts['schema']}",
            f"zugunruhe preview --survey SURVEY.ep --schema {artifacts['schema']}",
        ])
        return 0
    if args.command == "preview":
        data = run_ep(["humanize", "preview", "--survey", str(args.survey), "--schema", str(args.schema)])
        preview_url = str(data.get("preview_url", ""))
        inferred_manifest = args.survey.parent.parent / "manifest.json" if args.survey.parent.name == "edsl" else args.survey.parent / "manifest.json"
        verification_path, verification = verify_preview(args.survey, args.schema, preview_url, args.manifest or inferred_manifest)
        root = args.survey.parent.parent if args.survey.parent.name == "edsl" else args.survey.parent
        append_history(root, "zugunruhe preview", {"preview_url": preview_url, "verification": relative(root, verification_path), "verified": verification["verified"]})
        data = {**data, "verification": str(verification_path.resolve()), "audit": verification["audit"]}
        warnings = [] if verification["verified"] else ["The rendered Humanize contract audit failed; publication will be blocked unless explicitly overridden."]
        emit("zugunruhe preview", data, ["Open the preview URL and compare it with the source screenshots."], warnings)
        return 0
    if args.command == "publish":
        verified, reason, verification = valid_verification(args.survey, args.schema)
        if not verified and not args.allow_unverified_preview:
            raise RuntimeError(f"Publication blocked: {reason} Run `zugunruhe preview` again or pass --allow-unverified-preview after explicit review.")
        data = run_ep(["humanize", "create", "--survey", str(args.survey), "--schema", str(args.schema), "--name", args.name])
        root = args.survey.parent.parent if args.survey.parent.name == "edsl" else args.survey.parent
        append_history(root, "zugunruhe publish", {"human_survey_uuid": data.get("uuid"), "respondent_url": data.get("respondent_url")})
        warnings = [] if verified else [f"Published with --allow-unverified-preview: {reason}"]
        emit("zugunruhe publish", {**data, "preview_verification": verification}, ["Inspect the respondent URL before distributing it."], warnings)
        return 0
    if args.command == "patch-css":
        data = run_ep(["humanize", "css", "patch", args.human_survey_uuid, "--file", str(args.file)])
        root = args.file.parent.parent if args.file.parent.name == "edsl" else args.file.parent
        append_history(root, "zugunruhe patch-css", {"human_survey_uuid": args.human_survey_uuid, "css": relative(root, args.file)})
        emit("zugunruhe patch-css", data, ["Reload the respondent preview and repeat the visual comparison."])
        return 0
    output = args.output or args.survey_spec.parent / "survey-report.html"
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    spec = json.loads(args.survey_spec.read_text(encoding="utf-8"))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(manifest, spec, output.resolve(), args.manifest.resolve()), encoding="utf-8")
    append_history(args.manifest.parent, "zugunruhe report", {"report": relative(args.manifest.parent, output)})
    emit("zugunruhe report", {"report": str(output.resolve())}, [
        f"Review {args.survey_spec.resolve()} and {output.resolve()} against the source survey.",
        f"Import build_survey from {(args.survey_spec.parent / 'survey.py').resolve()}, then run it with EDSL / Expected Parrot.",
    ])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError, PlaywrightError) as error:
        print(json.dumps({
            "schema_version": CONTRACT_VERSION,
            "command": "zugunruhe",
            "status": "error",
            "data": {},
            "warnings": [],
            "errors": [{"code": "EXPECTED_ERROR", "message": str(error), "hint": "Check command inputs and run `zugunruhe doctor` for capability diagnostics."}],
            "next_steps": [],
        }, indent=2))
        return 1
