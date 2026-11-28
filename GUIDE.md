# Zugunruhe workflow guide

Identify the source instrument and the branches, embedded data and presentation behavior that respondents encounter. Capture the questionnaire with permission, then inspect the manifest for paths the capture could not traverse. Use a copy for review and conversion.

After capturing a survey into `captures/my-survey`, inspect the recorded state and next step.

```bash
zugunruhe agent status -C captures/my-survey
zugunruhe agent next -C captures/my-survey
```

Compare question wording, option order and routing with the captured source. Exercise representative paths in the EDSL preview and record unresolved differences. Produce the reviewed Survey handoff before any decision to publish it.

[Package setup and reference](README.md)
