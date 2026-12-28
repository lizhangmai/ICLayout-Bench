# Reporting and recovery

Keep experiment.json, the exact TOML and every result directory. Each
result.json retains the measured condition, evaluation, execution, evidence
inventory and available usage. Review disclosure rights before sharing
prompts, paths, logs or artifacts.

Use `python -m benchmarking.skills report` on experiment directories or
explicit participant result.json paths. A file selection cannot
establish schedule coverage. Keep the JSON report and both CSV tables.
Compare only matched task contexts. Report common-task counts, attempt
counts, missing scores and known timing coverage alongside means.
Candidate pass rates count independent passes among decided records, including
no submission in the denominator and excluding provider, runner and
infrastructure errors. Inspect `service_outcomes` for the original counts.
A candidate may have passed before interruption. A timeout or
agent error can still give the attempt zero. These rates and means are
derived statistics. Use the recorded run score for each attempt.

- Check `comparison.json` for incomplete entries even after a nonzero exit.
  Separate infrastructure and harness configuration errors from layout
  rejections, no submission, budget exhaustion and agent errors. Unknown
  scores and costs remain null. Do not claim coverage for missing repetitions.
- Inspect the original failure category, termination, service outcome and
  execution evidence. Do not replace structured verdicts with log guesses.
- For interrupted batches use `python -m benchmarking.run --status --output DIR`.
  For a skill experiment, first inspect the recorded selection.
  `python -m benchmarking.skills run --resume --config FILE --output DIR --dry-run --json`
  Only after authorization, repeat without `--dry-run`. Omit `--case`.
  The manifest fixes the subset, repetitions and directories. Keep the
  original TOML, image, CLI and Bench environment. The original deadline
  applies. A missing record requires investigation before continuation.
- For a batch created directly with `benchmarking.run`, retain all original
  selection arguments including every `--case`. Omitting a filter may start
  new cases. To settle existing sessions without a model call, use
  `python -m benchmarking.run --collect-only --output DIR` with the intended
  case selection. This can close sessions. Never replace attempts, publish
  results or restart a paid run implicitly. Generate a fresh report afterward.
