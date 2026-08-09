# Agent Guide for Zugunruhe

This repository contains `zugunruhe`, an agent-focused CLI for migrating hosted Qualtrics and SurveyMonkey surveys to EDSL / Expected Parrot.

Use the CLI itself as the state-aware source of truth:

```bash
zugunruhe guide
zugunruhe next -C <capture-directory>
```

Run `next` after every completed stage and follow its `next_steps`. Generate Humanize styling with `zugunruhe style`, then use `zugunruhe preview` for visual review before `zugunruhe publish`. Use a test or disposable survey link when crawling. Treat generated EDSL and inferred routing as a draft until question wording, options, validation, display/skip logic, randomization, quotas, embedded data, and termination behavior have been checked against the source instrument.
