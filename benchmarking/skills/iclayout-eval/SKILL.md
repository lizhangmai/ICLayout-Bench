---
name: iclayout-eval
description: Set up ICLayout-Bench for researchers, select tasks, run isolated agent experiments, evaluate existing GDS files and compare recorded outcomes. Use outside participant sessions.
---

# Evaluate ICLayout-Bench experiments

Work on the trusted researcher host. Never supply a solver with the checkout,
full Dataset, past results or evaluator inputs. Do not use this skill in the
solver session. A user-installed skill does not enter native runs.

1. For setup or a new condition read [Experiment setup](references/experiment.md).
   Start with a copy of the [Codex](assets/codex.toml) or
   [Claude Code](assets/claude-code.toml) two-task template.
   Use Python 3.12+ with a matching Bench install. For local runs check Docker,
   Bubblewrap, the selected image and the actual harness CLI.
   ```sh
   python -m benchmarking.skills doctor --harness codex --json
   python -m benchmarking.skills list --dataset "$DATASET" --json
   ```
2. Confirm the authorized Dataset, tasks, harness, model, effort, repetitions,
   provider access and output. Review TOML and any declared executables before
   launch. Resolve the selection first. A dry run can fetch Dataset files.
   ```sh
   python -m benchmarking.skills run --config experiment.toml --case "$TASK" --output results/a --dry-run --json
   ```
3. Only for an authorized experiment, repeat without `--dry-run` in the same
   fresh destination. This can spend money and send task content to a provider.
   The runner provisions each session and independently judges frozen submissions.
   For an existing GDS use standalone evaluation in the setup reference.
4. Inspect status and [reporting and recovery](references/results.md). For
   one experiment omit the second input. For an interrupted skill run use
   `python -m benchmarking.skills run --resume` with its original manifest.
   ```sh
   python -m benchmarking.run --status --output results/a
   python -m benchmarking.skills report results/a results/b --output results/reports/comparison --json
   ```
5. Return the experiment and report paths, conditions, scheduled and finished
   counts, failures, unknowns and coverage. Distinguish terminal rejections
   from interrupted runs and infrastructure errors. Use recorded scores and
   derived statistics directly. Never infer a missing score, cost or model
   version. Keep all raw evidence private pending review.
