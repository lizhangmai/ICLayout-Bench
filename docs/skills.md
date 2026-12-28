# Official Agent Skills

## Design and compatibility

The package ships one portable directory per role. Both use the Agent Skills
`SKILL.md` format with `name`, `description` and relative references. There are
no client-specific hooks, preapproved tools or bundled circuits. The host
agent decides when to read instructions and still enforces its normal permissions.

| Layer | Responsibility |
| --- | --- |
| `iclayout-bench` and `iclayout-eval` | Route a participant to a scoped session or a researcher to experiment operations. |
| `python -m benchmarking.skills` and existing [commands](architecture.md#execution-entry-points) | Manage discovery links, project solver inputs, launch or resume a condition and export structured comparisons. |
| Dataset, runner, service and results APIs | Own selection, identities, isolation, submission receipts, budgets, evaluation and statistics. |
| [EDA backends](tools.md#evaluation-backends) | Prepare declared resources and run tools on the frozen candidate. |

Skills and their CLI come from the same Bench installation. Use the same
Python environment in the agent's shell. Existing TOML, HTTP, result formats
and CLI entry points remain valid. The extra experiment record is a sidecar.
It never changes a solver prompt, evaluation binding or score.
For compatibility, check `python -m benchmarking.skills --help` and
`python -m benchmarking.skills run --help` in the selected environment.
A runner installed without the skills module can supply participant results
for analysis in another environment. Keep the original runner for recovery.

## Trust boundary

Local browsing and input staging require a trusted public Dataset. Anyone
with access to the checkout, full Dataset or evaluator account can read or
change local files. A skill, a manifest and read-only file modes cannot
enforce a blind evaluation. Keep author assets, previous attempts, credentials,
other tasks and the evaluator outside the participant's account and mounts.
Use the [native sandbox](running.md#shared-native-isolation) and the separate
EDA workspace for experiments. Network access to a provider and operator
control of a local machine remain trust assumptions. Local results are
`self_run`.

An installed skill helps the outer agent. Native harnesses do not inherit it.
An explicitly supplied participant instruction belongs in a declared
[scheme](running.md#participant-tool-schemes) and constitutes a separate
condition. Never mount a project, skill collection or researcher home into a
solve. A scoped participant uses only [session operations](architecture.md#operations).

## Install and discover

Use Python 3.12+ with a Bench distribution containing `benchmarking.skills`.
For development, run `uv sync --locked --extra results` in the checkout and
use `uv run --locked python` there. For use from other workspaces, install
the wheel or run `python -m pip install .` from the checkout in a persistent
environment. Make that interpreter available in your agent's shell.

```bash
# User scope. Choose one client or use --agent all for both.
python -m benchmarking.skills install --agent codex
python -m benchmarking.skills install --agent claude
python -m benchmarking.skills check --agent all --json
python -m benchmarking.skills uninstall --agent all

# Alternatively, install one role in the current project.
python -m benchmarking.skills install --agent codex --project . --role participant
python -m benchmarking.skills check --agent codex --project . --role participant
```

| Client | Project / user directory | Example prompt |
| --- | --- | --- |
| Codex | `.agents/skills` / `~/.agents/skills` | `$iclayout-bench summarize the requirements for the selected public task` |
| Claude Code | `.claude/skills` / `~/.claude/skills` | `/iclayout-eval compare results/a and results/b and show score and timing coverage` |

The default is both roles. Use `--role evaluator` on a researcher-only project.
Choose one scope to avoid duplicate discovery. Commands manage absolute
directory symlinks to the selected Python package. They require a writable
destination and symlink support. A repeated install is safe. Upgrading the
package in place updates linked instructions. Before moving or deleting the
installation, uninstall with the same interpreter, agent, role and scope.
Conflicting entries and symlinked parent directories are refused. Inspect
the paths with `check` and preserve unrelated files. Never commit machine-local
links or install from an untrusted checkout. No agent settings are edited.

Restart the client in a trusted project if the skills do not appear. Check
the skill picker in Codex or the slash menu in Claude Code. Discovery depends
on client version, trust, policy and launch mode. Explicit invocation avoids
depending on automatic matching. GitHub Copilot also recognizes the
`.agents/skills` convention. For other compatible clients, install either
complete directory from `benchmarking/skills/` under its original name in
the client's discovery path. Keep references with the entrypoint and update
copies, including any assets, with the package. Client discovery does not imply native runner support.

## Browse a task

Set DATASET to an authorized public snapshot directory for offline work.
With a repository ID, the first lookup may download the Dataset. Use
`--revision COMMIT` for a repository and `--offline` to require cached files.

```bash
export DATASET=lizhangmai/ICLayout-Bench
TASK=freepdk45.nangate45-pdk.NAND2_X1
python -m benchmarking.skills list --dataset "$DATASET" --json
python -m benchmarking.skills describe "$TASK" --dataset "$DATASET"
python -m benchmarking.skills init "$TASK" --dataset "$DATASET" --output new-inputs
```

All three commands accept `--selection core` (default) or `--selection all`
and use the verified native test table. Use an exact ID. Contracts marked
private or declaring an author reference are skipped. Dataset operators
must still verify public distribution rights. The preview includes the
declared problem and solver manifest. Paths in the manifest describe the
eventual sandbox. The new directory contains only the verified files that
would mount under `/task`. It contains no writable solve workspace or PDK.

For example, ask an assigned controller to “work on the supplied task,
check the current GDS if permitted and return the final submission receipt.”
The agent authors the layout. The [controller interface](running.md#custom-controllers)
and [submission protocol](architecture.md#workspace-task-and-submissions)
supply scoped tools, command timeouts, process feedback and explicit submit.
With an existing scoped client, `python -m benchmarking.client check --key check-1 --seconds 600`
bounds that check. The [standalone evaluator](running.md#standalone-evaluation)
accepts an existing GDS on the researcher host without running a model.

## Run and compare

[Set up the image](tools.md#prebuilt-images-and-local-builds) and authenticate
the chosen [harness](running.md#harness-configuration). Use an explicit model
and supported effort in `experiment.toml`. The following example uses the
exported DATASET variable from the previous section. For a bounded example,
copy `assets/codex.toml` or `assets/claude-code.toml` from the installed
`iclayout-eval` directory listed by `check`. Replace the model placeholder
and confirm the effort before launch. The templates select NAND2_X1 and
ota_5t from the public core split. The inline example below relies on
`--case` to restrict the run.

```toml
harness = "codex"
model = "your-model-id"
effort = "medium"
concurrency = 1
repetitions = 1

[dataset]
source_env = "DATASET"
name = "core"
split = "test"
```

```bash
python -m benchmarking.skills doctor --harness codex --timeout 20
python -m benchmarking.skills run --config experiment.toml --case "$TASK" --output results/a --dry-run --json

# The next command launches a real participant and may incur provider charges.
python -m benchmarking.skills run --config experiment.toml --case "$TASK" --output results/a --json
python -m benchmarking.run --status --output results/a
python -m benchmarking.skills report results/a --output results/reports/a --json
```

The doctor checks the host, Python dependencies, Bubblewrap execution, local
image ID and optionally the agent's version. The timeout is per probe. Select
a custom image with `--image IMAGE` on doctor and run. Neither the doctor nor
dry run tests sign-in, quota, licenses, EDA jobs or PDK readiness. Only use
reviewed configurations. A run can execute declared programs, prepare resources
and send task data to the selected provider. Observe Dataset, tool and PDK
licenses. The installer and doctor never provision them.

Run accepts one condition with a [Dataset table](running.md#static-dataset-inputs)
and a new output directory. Repeat `--case` to narrow the configured subset,
or omit it to run all selected tasks. `--offline` limits Dataset fetching only.
Solve hours and [EDA timeouts](tools.md#evaluation-time-limits-and-cancellation)
follow the existing protocol. Use [benchmarking.run](running.md#multiple-conditions-and-repetitions)
for matrices and background execution.

For a second condition, keep tasks, repetitions, evaluator and limits fixed.
Use another configuration with its own model, harness and effort, then run
into a fresh `results/b`. Compare the two directories with

```bash
python -m benchmarking.skills report results/a results/b --output results/reports/ab
```

You can also supply explicit participant `result.json` files from the
standard runner, including unfinished cases. A file selection cannot establish
completeness against a schedule. Avoid selecting the same session twice. For service results or
additional cost tables use [structured analysis](running.md#structured-analysis).

### Resume a skill experiment

Use the original environment, TOML and experiment directory. Inspect status
and preview the saved selection before authorizing a continuation.

```bash
python -m benchmarking.run --status --output results/a
python -m benchmarking.skills run --config experiment.toml --output results/a --resume --dry-run --json
```

Omit `--case` on recovery. The CLI reads the original tasks, repetitions and
timestamped directories from `experiment.json`. A missing case record,
changed configuration or mismatched identity blocks dispatch. A dry run
checks the schedule and resolved selection. Removing `--dry-run` also binds
the current runtime, image and inputs to the recorded identities before
resuming or skipping finished work. Supply the original `--image` for older
manifests without a recorded image. The original deadline still applies.

For [native runner recovery](running.md#failure-recovery) retain all original
selection arguments. A bare `benchmarking.run --resume` can add unselected
tasks to an existing directory. Collection with `--collect-only` can close
existing sessions without launching a model. Preserve every attempt and
generate a fresh report after recovery.

## CLI and data contracts

Every subcommand supports `--help` and a trailing `--json`. Normal output is
human-readable. JSON mode writes one object to stdout for completed operations.
Progress and diagnostics go to stderr. For example, a run with an unfinished
slot can return this illustrative response.

```json
{"format":"iclayout-skills-v1","command":"run","ok":false,"data":{"experiment":"results/a/experiment.json","states":{"suspended":1},"scheduled":1}}
```

Exit 0 means the operation completed. It does not imply a passing layout.
Exit 1 indicates a negative check, a failed or incomplete batch, or a report
with unfinished runs or error outcomes. Inspect the returned data and evidence.
Invalid arguments, input or setup errors exit 2 with diagnostics on stderr and
no JSON object. A dependency missing before Python starts requires repairing
the installation first.

| Command | Fields under `data` |
| --- | --- |
| `install`, `check`, `uninstall` | `links` with client, skill, absolute path and state (`linked`, `absent`, `conflict`), plus `skills` hashes. |
| `doctor` | `benchmark`, `python`, `image`, `checks` with name, ok, detail and remediation on failure. |
| `list` | `dataset`, `selection`, `index_sha256`, ordered `tasks` with ID, process, collection, title, hours and core membership. |
| `describe`, `init` | Same selection metadata, one `task`, `task_sha256`, `problem`, `description`. Init adds the staged `inputs` path. |
| `run` | Dry run gives `dry_run`, `selection`, `output`. Launch gives `experiment`, `states`, `scheduled`. |
| `report` | `output`, `terminal`, `incomplete`, `errors`, `conditions`. |

## Evidence and interpretation

- Preserve the exact TOML, selected Dataset revision, package, images and
  original result trees. Before dispatch, `experiment.json`
  (`iclayout-experiment-v1`) records UTC time, platform, Python and Bench
  identities, image, TOML digest, selection, available skill hashes and expected
  task/repetition paths with runner identity digests. The schedule digest
  covers the selection and ordered runs. These checks catch inconsistencies
  in local records. They provide no protection against deliberate rewriting
  of the whole tree. Skill hashes use SHA-256 over canonical JSON mapping
  relative Markdown and TOML paths to their byte SHA-256.
  They identify available instructions. They do not attest that a client read
  them. Record the outer client version and actual invocation separately.
- [Per-run results](running.md#read-a-run) retain the requested and resolved
  condition, CLI version, task, PDK and tool bindings, submissions, verification,
  failures, attempt history and available usage. Keep the original logs for
  diagnostics. Missing seeds, provider revisions, tool-call counts and costs
  cannot be inferred. Record them separately only when measured. Repetition
  does not guarantee deterministic model sampling.
- `comparison.json` (`iclayout-comparison-v1`) contains source paths and digests,
  coverage, individual runs, incomplete slots and the archive's task contexts,
  conditions, cells and totals. It reports supplied records without independent
  archive verification. Preserve their evaluation modes. `runs.csv` and
  `cells.csv` are structured inputs for publication tables. Review and typeset
  them separately. Run rows include the recorded Bench version and commit,
  task and candidate digests, completed process checks and measured model
  requests. Neither count represents all tool calls. Unknown values are
  JSON null or blank CSV fields.
- The recorded `service_score` is distinct from candidate quality.
  The comparison `score` stays unknown for infrastructure errors, interrupted
  runners, provider access or availability failures and unclassified failures.
  Cell `service_outcomes` counts original verdicts. The derived `outcomes`
  and CSV counts classify these excluded records as errors. An explicit
  agent error or exhausted budget retains its recorded attempt score.
  Candidate pass rate divides independent passes by decided records in a
  cell (pass, fail or no submission, excluding runner and infrastructure
  errors). An empty denominator gives null. The rate can include a passing
  candidate whose attempt scored zero after
  budget exhaustion. Inspect outcome, termination, harness and evaluator
  failure fields together. Cell means and wall times cover known values.
  [Common-task totals](running.md#comparisons) use fully measured contexts.
  Per-task solver resources belong to the comparison context alongside
  evaluator, limits and mode. Different PDKs across tasks can share a model
  column. Different resources on the same task prevent a matched comparison.
  Solver image, prompt, CLI and tool scheme remain condition fields.
  Incomplete schedules suppress overall means. None of these aggregates
  replaces an [official score](tasks.md#task-scoring).

## Troubleshooting

| Observation | Action |
| --- | --- |
| Missing skill or module | Check the interpreter and scope, rerun `check` and reopen the client with skill discovery enabled. |
| Host or dependency probe fails | Follow the reported fix. Check the Docker daemon, namespace policy, image, Ciel dependencies and proxy settings. |
| No usable temporary directory | Allow a writable temporary directory for the Python process, including during offline Dataset previews. Keep official inputs read-only. |
| Unknown task | Reuse the full ID, same revision and selection. Check [Dataset loading](tools.md#dataset-loading). |
| Output exists | Preserve it. Use a new destination or explicitly recover the existing run. |
| Submission rejected | Check the exact relative path, regular file and byte limit. Only accepted snapshots can be judged. |
| Verification fails | Retain the independent outcome, measurements and logs. A conclusive rejection can score zero. |
| Agent error or expired budget | Report the recorded termination independently of the candidate verdict. |
| Missing result, suspended worker, provider or evaluator error | Inspect status and diagnostic categories. Recover the environment before resuming. Keep unobserved scores unknown. |
