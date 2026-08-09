# zugunruhe

`zugunruhe` is an agent-focused CLI for migrating existing Qualtrics and SurveyMonkey surveys to EDSL / Expected Parrot. It gives coding agents a staged, machine-readable workflow instead of requiring them to coordinate separate capture and conversion scripts.

The name comes from the migratory restlessness birds show before departure: the survey is getting ready to move.

## Install

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/playwright install chromium
```

## Agent workflow

Start with the built-in guide, and call `next` after each stage:

```bash
zugunruhe guide
zugunruhe next -C captures/my-survey
```

Commands return a stable JSON envelope containing `data`, `warnings`, `errors`, and `next_steps`. The normal migration is:

```bash
zugunruhe inspect 'https://example.qualtrics.com/jfe/form/…' --output captures/my-survey
zugunruhe migrate captures/my-survey/manifest.json --output captures/my-survey/edsl
zugunruhe report captures/my-survey/manifest.json captures/my-survey/edsl/survey_spec.json --output captures/my-survey/edsl/survey-report.html
```

`inspect` drives the rendered survey, captures screenshots and HTML, and probes bounded alternate answer paths. `migrate` produces `survey.py`, `personas.py`, `survey_spec.json`, and `persona_spec.json`. `report` combines screenshots, reconstructed questions, and inferred routing into an auditable HTML view.

## Safety and review boundary

Hosted surveys may save partial responses on navigation, and a generic Next button can submit the last page. Use a test survey or disposable response link. Zugunruhe avoids buttons explicitly labelled Submit or Finish, but cannot guarantee that the platform will not record a response.

Browser reconstruction is evidence-producing, not authoritative. Before running a migrated study, compare wording, answer options, validation, display logic, embedded data, quotas, randomization, and termination behavior against the source survey. Inferred skip rules in `survey_spec.json` always require human review.
