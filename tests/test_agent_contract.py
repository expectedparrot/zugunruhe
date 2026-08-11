import json
from pathlib import Path

from zugunruhe.agent_contract import DOCS, SAFETY
from zugunruhe.workflow import main


def invoke(capsys, argv):
    assert main(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "1.0"
    assert payload["status"] == "ok"
    return payload


def complete_manifest(root: Path):
    (root / "manifest.json").write_text(json.dumps({
        "survey_url": "file:///safe-survey.html",
        "traversal_complete": True,
        "failed_paths": [],
        "diagnostic_limits": {"max_pages": None, "max_branches": None},
        "pages": [],
    }), encoding="utf-8")


def test_six_agent_commands_are_versioned_json_and_read_only(tmp_path, capsys):
    commands = [
        ["agent", "guide"], ["agent", "next", "-C", str(tmp_path)],
        ["agent", "status", "-C", str(tmp_path)], ["agent", "history", "-C", str(tmp_path)],
        ["agent", "docs", "list"], ["agent", "docs", "show", "review"],
    ]
    before = list(tmp_path.rglob("*"))
    for command in commands:
        invoke(capsys, command)
    assert list(tmp_path.rglob("*")) == before


def test_next_is_deterministic_and_action_is_executable_shape(tmp_path, capsys):
    first = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    second = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    assert first == second
    action = first["recommended_action"]
    assert action["id"] == "inspect_source"
    assert action["cwd"] == [str(tmp_path.resolve())]
    assert action["argv"][:2] == ["zugunruhe", "inspect"]
    for key in ("mutates_local_state", "external_side_effect", "requires_user_approval", "reason", "input_artifacts", "resulting_artifacts", "safety_warnings"):
        assert key in action


def test_incomplete_capture_is_never_migration_complete(tmp_path, capsys):
    (tmp_path / "manifest.json").write_text(json.dumps({"traversal_complete": False, "failed_paths": [], "diagnostic_limits": {}, "pages": []}), encoding="utf-8")
    data = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    assert not data["terminal"]
    assert data["recommended_action"]["id"] == "repair_capture"
    assert data["state"]["blockers"][0]["code"] == "INCOMPLETE_CAPTURE"


def test_agent_walks_to_terminal_handoff(tmp_path, capsys):
    complete_manifest(tmp_path)
    assert invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]["recommended_action"]["id"] == "migrate_to_edsl"
    edsl = tmp_path / "edsl"
    edsl.mkdir()
    for name in ("survey_spec.json", "survey.py", "humanize.json", "humanize.css", "theme.json", "survey-report.html"):
        (edsl / name).write_text("{}", encoding="utf-8")
    review_dir = tmp_path / ".zugunruhe"
    review_dir.mkdir()
    review_dir.joinpath("review.json").write_text(json.dumps(DOCS["review"]["example"]), encoding="utf-8")
    data = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    assert data["terminal"] is True
    assert data["recommended_action"]["id"] == "handoff_edsl_survey"
    assert data["recommended_action"]["argv"] == []


def test_review_action_returns_schema_and_example(tmp_path, capsys):
    complete_manifest(tmp_path)
    edsl = tmp_path / "edsl"
    edsl.mkdir()
    for name in ("survey_spec.json", "survey.py", "humanize.json", "humanize.css", "theme.json", "survey-report.html"):
        (edsl / name).write_text("{}", encoding="utf-8")
    action = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]["recommended_action"]
    assert action["id"] == "review_migration"
    review_dir = tmp_path / ".zugunruhe"
    review_dir.mkdir(exist_ok=True)
    review_dir.joinpath("review.json").write_text(json.dumps(DOCS["review"]["example"]), encoding="utf-8")
    terminal = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    assert terminal["terminal"] is True
    assert terminal["recommended_action"]["input_artifacts"] == ["edsl/survey.py"]
    assert action["schema"] == DOCS["review"]["schema"]
    assert action["example"] == DOCS["review"]["example"]


def test_doctor_is_nonmutating(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    payload = invoke(capsys, ["doctor"])
    assert payload["data"]["mutated"] is False
    assert list(tmp_path.iterdir()) == []


def test_local_docs_contain_canonical_metadata():
    html = Path("docs/index.html").read_text(encoding="utf-8")
    for document in DOCS.values():
        assert document["title"] in html
        assert document["summary"] in html
    for rule in SAFETY:
        assert rule in html
    readme = Path("README.md").read_text(encoding="utf-8")
    for command in ("guide", "next", "status", "history", "docs list", "docs show review"):
        assert f"zugunruhe agent {command}" in readme
    assert "https://expectedparrot.github.io/zugunruhe/" in readme
    assert len(html.split()) >= 3_000
    for section in ("fixture", "manifest", "migrate", "matrix", "style", "report", "ep", "preview", "review", "live", "trouble", "safety"):
        assert f'id="{section}"' in html


def test_expected_failure_is_structured_without_traceback(tmp_path, capsys):
    code = main(["migrate", str(tmp_path / "missing.json")])
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert code == 1
    assert payload["status"] == "error"
    assert payload["errors"][0]["code"] == "EXPECTED_ERROR"
    assert "Traceback" not in output


def test_publish_requires_current_preview_verification(tmp_path, capsys, monkeypatch):
    edsl = tmp_path / "edsl"
    edsl.mkdir()
    survey = edsl / "survey.ep"
    schema = edsl / "humanize.json"
    survey.write_text("survey", encoding="utf-8")
    schema.write_text('{"survey":{"custom_css":"body { color: black; }"}}', encoding="utf-8")
    called = False

    def fake_run_ep(_arguments):
        nonlocal called
        called = True
        return {"uuid": "survey-id", "respondent_url": "https://example.test/respond"}

    monkeypatch.setattr("zugunruhe.workflow.run_ep", fake_run_ep)
    assert main(["publish", "--survey", str(survey), "--schema", str(schema), "--name", "Draft"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert "Publication blocked" in payload["errors"][0]["message"]
    assert called is False

    assert main(["publish", "--survey", str(survey), "--schema", str(schema), "--name", "Draft", "--allow-unverified-preview"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert called is True
    assert payload["warnings"]


def test_safe_fixture_exercises_capture_to_review(tmp_path, capsys):
    fixture = Path("examples/safe-survey.html").resolve().as_uri()
    assert main(["inspect", fixture, "--output", str(tmp_path)]) == 0
    capsys.readouterr()
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["traversal_complete"] is True
    assert manifest["diagnostic_limits"] == {"max_pages": None, "max_branches": None}
    assert main(["migrate", str(tmp_path / "manifest.json")]) == 0
    capsys.readouterr()
    assert main(["style", str(tmp_path / "manifest.json")]) == 0
    capsys.readouterr()
    assert main(["report", str(tmp_path / "manifest.json"), str(tmp_path / "edsl/survey_spec.json")]) == 0
    capsys.readouterr()
    action = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]["recommended_action"]
    assert action["id"] == "review_migration"
    history_before = invoke(capsys, ["agent", "history", "-C", str(tmp_path)])["data"]["events"]
    assert [event["command"] for event in history_before] == ["zugunruhe inspect", "zugunruhe migrate", "zugunruhe style", "zugunruhe report"]
    assert invoke(capsys, ["agent", "history", "-C", str(tmp_path)])["data"]["events"] == history_before
    review_dir = tmp_path / ".zugunruhe"
    review_dir.mkdir(exist_ok=True)
    review_dir.joinpath("review.json").write_text(json.dumps(DOCS["review"]["example"]), encoding="utf-8")
    terminal = invoke(capsys, ["agent", "next", "-C", str(tmp_path)])["data"]
    assert terminal["terminal"] is True
    assert terminal["recommended_action"]["input_artifacts"] == ["edsl/survey.py"]
