import json
import asyncio

from playwright.async_api import async_playwright

from zugunruhe.cli import parser, questions
from zugunruhe.edsl_export import export, survey_spec
from zugunruhe.styling import build_humanize_css, write_style_artifacts
from zugunruhe.workflow import main, next_steps, project_state


def test_guide_is_agent_readable(capsys):
    assert main(["guide"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["command"] == "zugunruhe guide"
    assert payload["next_steps"]


def test_inspect_has_no_default_page_cap():
    args = parser().parse_args(["https://example.com"])
    assert args.max_pages is None
    assert args.max_branches is None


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


def test_surveymonkey_matrix_remains_one_structured_question():
    async def extract():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page()
            await page.set_content('''<fieldset><legend>Rate these</legend><div role="grid">
              <div role="row"><div role="columnheader">1</div><div role="columnheader">2</div></div>
              <div role="row"><div role="rowheader">Content</div><input type="radio" name="content" value="a"><input type="radio" name="content" value="b"></div>
              <div role="row"><div role="rowheader">Venue</div><input type="radio" name="venue" value="a"><input type="radio" name="venue" value="b"></div>
            </div></fieldset>''')
            result = await questions(page)
            await browser.close()
            return result

    extracted = asyncio.run(extract())
    assert len(extracted) == 1
    assert extracted[0]["type"] == "matrix"
    assert extracted[0]["items"] == ["Content", "Venue"]
    assert extracted[0]["options"][0]["label"] == "1"


def test_mixed_choice_and_text_controls_are_separate_questions():
    async def extract():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch()
            page = await browser.new_page()
            await page.set_content('''<fieldset><legend>Choose a score</legend>
              <label><input type="radio" name="score" value="1">1</label>
              <label><input type="radio" name="score" value="2">2</label>
              <label>How could this improve?<textarea name="score_comment"></textarea></label>
            </fieldset>''')
            result = await questions(page)
            await browser.close()
            return result

    extracted = asyncio.run(extract())
    assert [item["name"] for item in extracted] == ["score", "score_comment"]
    assert [option["label"] for option in extracted[0]["options"]] == ["1", "2"]


def test_branch_exit_and_rejoin_rules_are_inferred():
    def raw(name, text, options):
        return {"name": name, "text": text, "types": ["radio"], "options": [{"label": option} for option in options]}

    yes = {"group": "attend", "index": 0, "label": "Yes"}
    no = {"group": "attend", "index": 1, "label": "No"}
    week1 = {"group": "week", "index": 0, "label": "Week 1"}
    week2 = {"group": "week", "index": 1, "label": "Week 2"}
    manifest = {"pages": [
        {"id": "attend_page", "path": [], "questions": [raw("attend", "Attend?", ["Yes", "No"])]},
        {"id": "week_page", "path": [[yes]], "questions": [raw("week", "Week?", ["Week 1", "Week 2"])]},
        {"id": "end_page", "path": [[no]], "questions": []},
        {"id": "week1_page", "path": [[yes], [week1]], "questions": [raw("week1_meeting", "Meeting", ["A"])]},
        {"id": "week2_page", "path": [[yes], [week2]], "questions": [raw("week2_meeting", "Meeting", ["B"])]},
        {"id": "ratings_page", "path": [[yes], [week1], [{"group": "week1_meeting", "index": 0, "label": "A"}]], "questions": [raw("rating", "Rating", ["1", "2"])]},
    ]}
    rules = survey_spec(manifest)["rules"]
    assert any(rule["next_question"] == "EndOfSurvey" for rule in rules)
    rejoins = {rule["question"] for rule in rules if rule["expression"] == "True" and rule["next_question"] == "rating"}
    assert rejoins == {"week1_meeting", "week2_meeting"}
