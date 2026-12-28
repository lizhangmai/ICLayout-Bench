# Experiment setup

Use the active environment containing this Bench version. From a trusted
checkout, `python -m pip install .` installs the package. For open EDA, use
Linux x86-64, Git, Docker and Bubblewrap. Inspect `python -m benchmarking.eda image`
and pull the selected image if authorized. Use `--image IMAGE` consistently
on doctor and run for an override. The doctor checks local dependencies.
Authentication, provider quota, PDK preparation and task-specific backend
compatibility require separate verification. Never install licensed tools
or fetch restricted materials as part of skill setup.

Example experiment.toml for an authenticated Codex CLI, with placeholders
for the requested model and an approved Dataset supplied through the
DATASET environment variable. Export that variable before running.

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

For Claude Code select `claude-code` and a compatible model and effort.
Pin repository snapshots with `revision` in the Dataset table. For a local
directory omit revision and preserve the input digests. Set `tasks` above
`[dataset]` or repeat `--case` to narrow the selection. Omitting both runs
the whole selection. Task hours are fixed. An extra instruction, tool or
solver image is a distinct condition. Preserve its declared scheme.

For a separately supplied GDS and its matching delivered case contract,
use a fresh output directory. This launches EDA without a model.

```sh
python -m benchmarking.evaluation evaluate "$CASE_TOML" "$GDS" --output results/candidate
```

Read report.json and the process exit code. Zero means passed, one means
rejected and two signals an error. Standalone candidate quality is separate
from a participant run score. Never submit it as a measured agent run.
