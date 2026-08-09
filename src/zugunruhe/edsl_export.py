from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any


def identifier(value: str, fallback: str) -> str:
    result = re.sub(r"[^a-zA-Z0-9_]+", "_", value).strip("_").lower()
    if not result or result[0].isdigit():
        result = f"q_{result}" if result else fallback
    return result[:64]


def unique_name(base: str, used: set[str]) -> str:
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def normalize_question(raw: dict[str, Any], page_number: int, question_number: int, used: set[str]) -> dict[str, Any]:
    raw_options = raw.get("options", [])
    options = []
    for option in raw_options:
        label = (option.get("label") or option.get("value") or "").strip()
        if label and label not in options:
            options.append(label)
    types = set(raw.get("types", []))
    if not types and raw.get("type"):
        types.add(raw["type"])
    if raw.get("type") == "matrix" or "matrix" in types:
        kind = "matrix"
    elif "radio" in types:
        kind = "multiple_choice"
    elif "checkbox" in types:
        kind = "checkbox"
    elif "number" in types:
        kind = "numerical"
    else:
        kind = "free_text"
    source_name = raw.get("name") or f"page_{page_number}_question_{question_number}"
    name = unique_name(identifier(source_name, f"q_{page_number}_{question_number}"), used)
    text = (raw.get("text") or raw.get("label") or f"Survey question {question_number}").strip()
    # Qualtrics question text can include every option when a dedicated heading is absent.
    for option in options:
        if text.endswith(option):
            text = text[: -len(option)].rstrip()
    result = {"name": name, "source_name": source_name, "text": text, "type": kind, "options": options}
    if kind == "matrix":
        result["items"] = list(dict.fromkeys(str(item).strip() for item in raw.get("items", []) if str(item).strip()))
    return result


def survey_spec(manifest: dict[str, Any]) -> dict[str, Any]:
    used: set[str] = set()
    questions: list[dict[str, Any]] = []
    page_questions: dict[str, list[str]] = {}
    source_names: dict[tuple[str, str], str] = {}
    path_to_page: dict[str, str] = {}

    for page_number, page in enumerate(manifest.get("pages", []), 1):
        page_id = page["id"]
        path_to_page[json.dumps(page.get("path", []), sort_keys=True)] = page_id
        page_questions[page_id] = []
        for question_number, raw in enumerate(page.get("questions", []), 1):
            question = normalize_question(raw, page_number, question_number, used)
            question["page_id"] = page_id
            questions.append(question)
            page_questions[page_id].append(question["name"])
            source_names[(page_id, str(question["source_name"]))] = question["name"]

    question_positions = {question["name"]: i for i, question in enumerate(questions)}
    edge_candidates: list[dict[str, Any]] = []
    for page in manifest.get("pages", []):
        path = page.get("path", [])
        if not path:
            continue
        parent_path = path[:-1]
        parent_id = path_to_page.get(json.dumps(parent_path, sort_keys=True))
        destination = page_questions.get(page["id"], [])
        if not parent_id:
            continue
        edge_candidates.append({"parent_id": parent_id, "destination": destination[0] if destination else "EndOfSurvey", "selected": path[-1]})

    # A single observed edge is ordinary linear navigation, not evidence of skip logic.
    # Infer rules only when alternate answers from the same page reached different pages.
    candidates_by_parent: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in edge_candidates:
        candidates_by_parent[edge["parent_id"]].append(edge)
    rules: list[dict[str, str]] = []
    for parent_id, edges in candidates_by_parent.items():
        if len({edge["destination"] for edge in edges}) < 2:
            continue
        for edge in edges:
            for selected in edge["selected"]:
                source = source_names.get((parent_id, str(selected.get("group", ""))))
                label = selected.get("label", "")
                if source and label:
                    rules.append({"question": source, "expression": f"{{{{ {source}.answer }}}} == {label!r}", "next_question": edge["destination"]})

        # Captured branch pages are stored sequentially in the draft, but each
        # branch must rejoin after the last sibling rather than fall through the
        # other sibling questions.
        branch_destinations = [edge["destination"] for edge in edges if edge["destination"] != "EndOfSurvey"]
        branch_positions = [question_positions[destination] for destination in branch_destinations if destination in question_positions]
        if len(set(branch_destinations)) > 1 and branch_positions:
            merge_position = max(branch_positions) + 1
            if merge_position < len(questions):
                merge_question = questions[merge_position]["name"]
                for destination in set(branch_destinations):
                    destination_page = next((q["page_id"] for q in questions if q["name"] == destination), None)
                    siblings = page_questions.get(destination_page, [])
                    if siblings:
                        rules.append({"question": siblings[-1], "expression": "True", "next_question": merge_question})

    # Keep only forward, non-duplicate jumps; EDSL rejects backward navigation.
    positions = {question["name"]: i for i, question in enumerate(questions)}
    deduped = []
    seen_rules = set()
    for rule in rules:
        key = tuple(rule.values())
        target_is_end = rule["next_question"] == "EndOfSurvey"
        if key not in seen_rules and (target_is_end or positions.get(rule["next_question"], -1) > positions.get(rule["question"], -1)):
            seen_rules.add(key)
            deduped.append(rule)
    return {"source_url": manifest.get("survey_url"), "questions": questions, "rules": deduped}


def persona_dimensions(spec: dict[str, Any]) -> dict[str, list[str]]:
    dimensions: dict[str, list[str]] = {}
    keywords = {
        "gender_identity": r"gender",
        "age_range": r"\bage\b",
        "annual_income": r"income",
        "education": r"education|degree|school",
        "vehicle": r"make.*model|current vehicle",
        "warranty_status": r"warranty",
        "service_experience": r"maintenance|service experience",
        "connected_app_status": r"app installed|connected app",
        "app_usage": r"how often.*app|app usage",
        "future_app_openness": r"continue using|open to.*app",
    }
    for trait, pattern in keywords.items():
        for question in spec["questions"]:
            if re.search(pattern, question["text"], re.I):
                dimensions[trait] = question["options"] or ["Varies by persona"]
                break
    dimensions.setdefault("household_context", ["Single-person household", "Couple", "Family with children"])
    dimensions.setdefault("driving_pattern", ["Urban commuting", "Suburban family travel", "Mixed commuting and road trips"])
    dimensions.setdefault("vehicle_priorities", ["Reliability and value", "Comfort and practicality", "Technology and convenience"])
    dimensions.setdefault("technology_comfort", ["Low", "Moderate", "High"])
    if dimensions.get("vehicle") == ["Varies by persona"]:
        dimensions["vehicle"] = [
            "2025 Honda Odyssey EX-L, purchased March 2025",
            "2023 Toyota Sienna XLE, purchased September 2023",
            "2022 Honda Pilot Touring, purchased June 2022",
            "2024 Kia Carnival SX, leased January 2024",
        ]
    return dimensions


def persona_spec(spec: dict[str, Any], count: int) -> dict[str, Any]:
    dimensions = persona_dimensions(spec)
    traits = list(dimensions)
    agents = []
    for index in range(count):
        agent_traits = {trait: values[(index + offset) % len(values)] for offset, (trait, values) in enumerate(dimensions.items())}
        agent_traits["persona_summary"] = (
            f"A synthetic survey respondent whose circumstances and preferences are internally consistent with persona {index + 1}. "
            "Answer from lived experience, keep dates and vehicle facts consistent, and do not invent uncertainty unless appropriate."
        )
        agents.append({"name": f"synthetic_respondent_{index + 1:03d}", "traits": agent_traits})
    codebook = {trait: trait.replace("_", " ").capitalize() for trait in traits}
    codebook["persona_summary"] = "Behavioral guidance and consistency constraints"
    return {"codebook": codebook, "agents": agents}


def render_survey(spec: dict[str, Any]) -> str:
    return '''from edsl import QuestionCheckBox, QuestionFreeText, QuestionMatrix, QuestionMultipleChoice, QuestionNumerical, Survey\nfrom edsl.surveys import EndOfSurvey\n\n\nQUESTION_SPECS = ''' + repr(spec["questions"]) + '''\nRULES = ''' + repr(spec["rules"]) + '''\n\n\ndef build_survey():\n    questions = []\n    for item in QUESTION_SPECS:\n        common = {"question_name": item["name"], "question_text": item["text"]}\n        if item["type"] == "multiple_choice":\n            question = QuestionMultipleChoice(**common, question_options=item["options"], include_comment=False)\n        elif item["type"] == "matrix":\n            question = QuestionMatrix(**common, question_items=item["items"], question_options=item["options"], include_comment=False)\n        elif item["type"] == "checkbox":\n            question = QuestionCheckBox(**common, question_options=item["options"] )\n        elif item["type"] == "numerical":\n            question = QuestionNumerical(**common)\n        else:\n            question = QuestionFreeText(**common)\n        questions.append(question)\n    survey = Survey(questions)\n    for rule in RULES:\n        target = EndOfSurvey if rule["next_question"] == "EndOfSurvey" else rule["next_question"]\n        survey = survey.add_rule(rule["question"], rule["expression"], target)\n    return survey\n\n\nsurvey = build_survey()\n'''


def render_personas(spec: dict[str, Any]) -> str:
    return '''from edsl import Agent, AgentList\n\n\nCODEBOOK = ''' + repr(spec["codebook"]) + '''\nPERSONAS = ''' + repr(spec["agents"]) + '''\n\n\ndef build_agent_list():\n    return AgentList([Agent(name=item["name"], traits=item["traits"], codebook=CODEBOOK) for item in PERSONAS], codebook=CODEBOOK)\n\n\nagents = build_agent_list()\n'''


def export(manifest_path: Path, output: Path, count: int) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    survey = survey_spec(manifest)
    personas = persona_spec(survey, count)
    output.mkdir(parents=True, exist_ok=True)
    (output / "survey_spec.json").write_text(json.dumps(survey, indent=2), encoding="utf-8")
    (output / "persona_spec.json").write_text(json.dumps(personas, indent=2), encoding="utf-8")
    (output / "survey.py").write_text(render_survey(survey), encoding="utf-8")
    (output / "personas.py").write_text(render_personas(personas), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(prog="zugunruhe migrate", description="Convert a zugunruhe manifest into EDSL artifacts.")
    parser.add_argument("manifest", type=Path, help="Capture manifest.json")
    parser.add_argument("-o", "--output", type=Path, default=Path("edsl-output"))
    parser.add_argument("--personas", type=int, default=12, help="Number of synthetic personas")
    args = parser.parse_args()
    export(args.manifest, args.output, args.personas)
    print(f"EDSL survey and personas written to {args.output.resolve()}")


if __name__ == "__main__":
    main()
