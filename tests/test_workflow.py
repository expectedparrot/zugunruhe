import json

from zugunruhe.edsl_export import export
from zugunruhe.styling import build_humanize_css, write_style_artifacts
from zugunruhe.workflow import main, next_steps, project_state


def test_guide_is_agent_readable(capsys):
    assert main(["guide"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["command"] == "zugunruhe guide"
    assert payload["next_steps"]


def test_next_tracks_artifacts(tmp_path):
    state = project_state(tmp_path)
    assert "zugunruhe inspect" in next_steps(state)[0]
    (tmp_path / "manifest.json").write_text('{"pages": []}', encoding="utf-8")
    state = project_state(tmp_path)
    assert "zugunruhe migrate" in next_steps(state)[0]


def test_export_minimal_manifest(tmp_path):
    source = tmp_path / "manifest.json"
    source.write_text('{"survey_url": "https://example.com", "pages": []}', encoding="utf-8")
    output = tmp_path / "edsl"
    export(source, output, 2)
    assert (output / "survey.py").exists()
    assert len(json.loads((output / "persona_spec.json").read_text())["agents"]) == 2


def test_style_translates_computed_theme(tmp_path):
    manifest = {"pages": [{"theme": {
        "body": {"font-family": "Arial", "background-color": "rgb(245, 245, 245)"},
        "question_text": {"color": "rgb(12, 34, 56)", "font-size": "18px"},
        "primary_button": {"background-color": "rgb(0, 90, 180)", "border-radius": "4px"},
    }}]}
    css = build_humanize_css(manifest)
    assert ".edsl-question-text" in css
    assert "rgb(0, 90, 180)" in css
    source = tmp_path / "manifest.json"
    source.write_text(json.dumps(manifest), encoding="utf-8")
    artifacts = write_style_artifacts(source, tmp_path / "edsl")
    schema = json.loads(open(artifacts["schema"], encoding="utf-8").read())
    assert schema["survey"]["custom_css"] == css
