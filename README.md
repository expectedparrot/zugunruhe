# zugunruhe

![An illustrated migratory bird traveling from the cold north to the summer isles](assets/readme-artwork.png)

`zugunruhe` is an agent-focused CLI for migrating existing Qualtrics and SurveyMonkey surveys to EDSL / Expected Parrot. It gives coding agents a staged, machine-readable workflow instead of requiring them to coordinate separate capture and conversion scripts.

The name comes from the migratory restlessness birds show before departure: the survey is getting ready to move.

## Install

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/playwright install chromium
```

## For coding agents

Treat Zugunruhe as a state-aware migration tool, not a one-shot converter. Start with the built-in guide, run `next` after every stage, parse the JSON envelope on stdout, inspect `warnings` and `errors`, and execute the returned `next_steps`:

```bash
zugunruhe guide
zugunruhe next -C captures/my-survey
```

Commands return a stable JSON envelope containing `data`, `warnings`, `errors`, and `next_steps`. The normal migration is:

```bash
zugunruhe inspect 'https://example.qualtrics.com/jfe/form/…' --output captures/my-survey
zugunruhe migrate captures/my-survey/manifest.json --output captures/my-survey/edsl
zugunruhe style captures/my-survey/manifest.json --output captures/my-survey/edsl
zugunruhe report captures/my-survey/manifest.json captures/my-survey/edsl/survey_spec.json --output captures/my-survey/edsl/survey-report.html
```

`inspect` drives the rendered survey, captures screenshots and HTML, probes bounded alternate answer paths, and records portable computed-style tokens. `migrate` produces `survey.py`, `personas.py`, `survey_spec.json`, and `persona_spec.json`. `style` maps source typography, colors, spacing, controls, and buttons onto EDSL Humanize selectors and writes `theme.json`, `humanize.css`, and `humanize.json`. `report` combines screenshots, reconstructed questions, and inferred routing into an auditable HTML view.

Do not impose page or branch caps for a real migration. By default `inspect` continues until its traversal queue is exhausted and probes every alternate answer. `--max-pages` and `--max-branches` are diagnostic escape hatches; a capped manifest records `traversal_complete: false`. A coding agent must not present a capped or failed-path capture as a completed migration.

Preview before publishing, then patch CSS iteratively if needed:

```bash
zugunruhe preview --survey survey.ep --schema captures/my-survey/edsl/humanize.json
zugunruhe publish --survey survey.ep --schema captures/my-survey/edsl/humanize.json --name "Migrated survey"
zugunruhe patch-css HUMAN_SURVEY_UUID --file captures/my-survey/edsl/humanize.css
```

## Safety and review boundary

Hosted surveys may save partial responses on navigation, and a generic Next button can submit the last page. Use a test survey or disposable response link. Zugunruhe avoids buttons explicitly labelled Submit or Finish, but cannot guarantee that the platform will not record a response.

Browser reconstruction is evidence-producing, not authoritative. Before running a migrated study, compare wording, answer options, validation, display logic, embedded data, quotas, randomization, and termination behavior against the source survey. Inferred skip rules in `survey_spec.json` always require human review.
