from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Sequence

from .cli import inspect_main
from .edsl_export import export
from .report import render


def emit(command: str, data: dict[str, Any], next_steps: list[str] | None = None) -> None:
    print(json.dumps({
        "schema_version": "1",
        "command": command,
        "status": "ok",
        "data": data,
        "warnings": [],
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
    }


def next_steps(state: dict[str, Any]) -> list[str]:
    directory = state["directory"]
    if not state["manifest"]:
        return [f"zugunruhe inspect SURVEY_URL --output {directory}"]
    if not state["survey_spec"]:
        return [f"zugunruhe migrate {state['manifest']} --output {directory}/edsl"]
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

    inspect = sub.add_parser("inspect", help="Traverse and capture a Qualtrics or SurveyMonkey survey")
    inspect.add_argument("url")
    inspect.add_argument("-o", "--output", default="zugunruhe-output")
    inspect.add_argument("--max-pages", type=int, default=20)
    inspect.add_argument("--max-branches", type=int, default=4)
    inspect.add_argument("--timeout", type=int, default=60_000)
    inspect.add_argument("--headed", action="store_true")

    migrate = sub.add_parser("migrate", help="Generate an EDSL Survey and synthetic AgentList source")
    migrate.add_argument("manifest", type=Path)
    migrate.add_argument("-o", "--output", type=Path)
    migrate.add_argument("--personas", type=int, default=12)

    report = sub.add_parser("report", help="Render an auditable migration report")
    report.add_argument("manifest", type=Path)
    report.add_argument("survey_spec", type=Path)
    report.add_argument("-o", "--output", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "guide":
        emit("zugunruhe guide", {
            "purpose": "Migrate an existing Qualtrics or SurveyMonkey instrument to EDSL / Expected Parrot.",
            "workflow": ["inspect", "migrate", "report", "human_review", "run_with_edsl"],
            "boundaries": [
                "Use a test or disposable survey link: traversal may persist partial responses.",
                "Never treat inferred skip logic as authoritative without comparing it to the source survey.",
                "Do not run migrated studies until question wording, options, validation, and routing have been reviewed.",
            ],
            "start_command": "zugunruhe inspect SURVEY_URL --output zugunruhe-output",
        }, ["zugunruhe next -C zugunruhe-output"])
        return 0
    if args.command == "next":
        state = project_state(args.directory)
        emit("zugunruhe next", state, next_steps(state))
        return 0
    if args.command == "inspect":
        forwarded = [args.url, "--output", args.output, "--max-pages", str(args.max_pages), "--max-branches", str(args.max_branches), "--timeout", str(args.timeout)]
        if args.headed:
            forwarded.append("--headed")
        manifest = inspect_main(forwarded)
        emit("zugunruhe inspect", {"manifest": str(manifest)}, [f"zugunruhe migrate {manifest} --output {manifest.parent / 'edsl'}"])
        return 0
    if args.command == "migrate":
        output = args.output or args.manifest.parent / "edsl"
        export(args.manifest, output, args.personas)
        emit("zugunruhe migrate", {
            "manifest": str(args.manifest.resolve()),
            "output": str(output.resolve()),
            "survey_spec": str((output / "survey_spec.json").resolve()),
            "survey_py": str((output / "survey.py").resolve()),
            "persona_spec": str((output / "persona_spec.json").resolve()),
            "personas_py": str((output / "personas.py").resolve()),
        }, [f"zugunruhe report {args.manifest} {output / 'survey_spec.json'} --output {output / 'survey-report.html'}"])
        return 0
    output = args.output or args.survey_spec.parent / "survey-report.html"
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    spec = json.loads(args.survey_spec.read_text(encoding="utf-8"))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(manifest, spec, output.resolve(), args.manifest.resolve()), encoding="utf-8")
    emit("zugunruhe report", {"report": str(output.resolve())}, [
        f"Review {args.survey_spec.resolve()} and {output.resolve()} against the source survey.",
        f"Import build_survey from {(args.survey_spec.parent / 'survey.py').resolve()}, then run it with EDSL / Expected Parrot.",
    ])
    return 0
