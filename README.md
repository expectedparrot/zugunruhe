# zugunruhe

![An illustrated migratory bird traveling from the cold north to the summer isles](assets/readme-artwork.png)

`zugunruhe` is an agent-focused CLI for migrating existing Qualtrics and SurveyMonkey surveys to EDSL / Expected Parrot. It gives coding agents a staged, machine-readable workflow instead of requiring them to coordinate separate capture and conversion scripts.

Read the [worked survey-migration tutorial](https://expectedparrot.github.io/zugunruhe/) or browse its [HTML source](docs/index.html).

The name comes from the migratory restlessness birds show before departure: the survey is getting ready to move.

Planning a study with Zugunruhe? Read the [workflow guide](GUIDE.md) before drafting the plan. It is available before installation.

## Install

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/playwright install chromium
```

## For coding agents

Treat Zugunruhe as a state-aware migration tool, not a one-shot converter. Start with the agent guide and ask for the next structured action after every stage:

```bash
zugunruhe agent guide
zugunruhe agent next -C captures/my-survey
zugunruhe agent status -C captures/my-survey
zugunruhe agent history -C captures/my-survey
zugunruhe agent docs list
zugunruhe agent docs show review
```

Every command returns a versioned JSON envelope. `agent next` returns one stable-ID recommended action, up to three alternatives, an explicit `cwd` and `argv`, mutation/external-effect/approval flags, artifact inputs and outputs, and safety warnings. Its read-only output is deterministic for a given project state. The short `guide` and `next` commands remain aliases.

The normal migration is:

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

`preview` now performs a rendered contract audit against the versioned current Humanize respondent DOM. It records selector coverage, representative computed-style comparisons, a screenshot, and hashes of the `.ep` survey and Humanize schema in `.zugunruhe/preview-verification.json`. `publish` refuses a missing, failed, or stale verification. After explicit review, `--allow-unverified-preview` is available as an auditable escape hatch. Unsupported logo or background assets are listed in `theme.json`; they are never silently inserted as rejected `url(...)` CSS.

## Safety and review boundary

Hosted surveys may save partial responses on navigation, and a generic Next button can submit the last page. Use a test survey or disposable response link. Zugunruhe avoids buttons explicitly labelled Submit or Finish, but cannot guarantee that the platform will not record a response.

Browser reconstruction is evidence-producing, not authoritative. Before running a migrated study, compare wording, answer options, validation, display logic, embedded data, quotas, randomization, and termination behavior against the source survey. Inferred skip rules in `survey_spec.json` always require human review.

Record an approved review at `.zugunruhe/review.json` using the schema and example returned by `zugunruhe agent docs show review`. Zugunruhe stops at a terminal EDSL Survey handoff. Preview is not publication, and publishing always requires explicit user approval.

Run `zugunruhe doctor` for non-mutating capability diagnostics. The same canonical workflow, safety, artifact, and review reference is available locally at [`docs/index.html`](docs/index.html).
