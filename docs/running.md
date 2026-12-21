# Running Experiments and Reading Results

This guide follows an experiment from installation and configuration through
execution, recovery and analysis. Use the [task contract](tasks.md) to interpret
requirements/scores and [Tools](tools.md) to prepare local EDA resources. The
[architecture and HTTP contract](architecture.md) defines isolation and service
integration.

- [Start an experiment](#start-an-experiment): installation, first run, configuration, conditions and scheduling.
- [Standalone evaluation](#standalone-evaluation): inspect a case or score your own GDS without a model.
- [Harness configuration](#harness-configuration): per-harness sign-in profiles, credentials and isolation.
- [Participant tool schemes](#participant-tool-schemes): instructions, MCP servers, solver images and layout adapters.
- [Custom controllers](#custom-controllers): benchmark your own agent program with `harness = "command"`.
- [Failure recovery](#failure-recovery): inspect, stop, continue, collect or replace unfinished work.
- [Results and analysis](#results-and-analysis): output files, usage/cost statistics, previews and archives.

## Start an experiment

### Experiment environment

Use Python 3.12+ and choose an installation method.

From PyPI:

```bash
python -m pip install iclayout-bench
```

From a downloaded wheel, replacing the path with your file:

```bash
python -m pip install /path/to/iclayout_bench-VERSION-py3-none-any.whl
```

From source:

```bash
git clone https://github.com/lizhangmai/ICLayout-Bench.git
cd ICLayout-Bench
python -m pip install .
```

The examples use `python` from the environment where Bench is installed. Choose
configuration and output paths to suit your workflow. Install and authenticate
the chosen native Agent CLI separately; see [harness configuration](#harness-configuration).

### First experiment

Local evaluation requires Linux x86-64, Docker, Bubblewrap (`bwrap`; see
[shared native isolation](#shared-native-isolation)), a compatible
[EDA image](tools.md#prebuilt-images-and-local-builds) and an explicit Dataset path
or repository ID. The package bundles no tasks. A published task Dataset excludes
author reference layouts and qualification evidence.

Save the following as `experiment.toml`. Replace the model ID and effort with
values supported by your authenticated native CLI. The public Dataset is
`lizhangmai/ICLayout-Bench`; replace `source` to use another Dataset ID or directory:

```toml
harness = "codex"
model = "your-model-id"
effort = "medium"
concurrency = 1
repetitions = 1

[dataset]
source = "lizhangmai/ICLayout-Bench"
name = "core"
split = "test"
```

Inspect the configuration and selected task:

```bash
python -m benchmarking.run \
  --config experiment.toml --case NAND2_X1 --dry-run
```

Dry-run resolves configuration, local connections and Dataset bindings without
model calls or Docker execution. It does not test credentials, quota or electrical
qualification.

Pull the default tools image, then run the same condition:

```bash
docker pull "$(python -m benchmarking.eda image)"
python -m benchmarking.run --config experiment.toml --case NAND2_X1
```

The runner creates the local service, isolated workspace and harness process,
then independently evaluates the submitted candidate and exports the result.
PDK installation and derived resource binding are automatic. This command makes
real model calls. Omit `--case` to execute the complete configured selection.
The runner defaults to the tools image published with the installed release
([image selection](tools.md#prebuilt-images-and-local-builds)); use `--image IMAGE`
or `ICLAYOUT_BENCH_IMAGE` to select another compatible image.
Results default to `results/experiment/<task-id>/<timestamp>/`; add
`--output /path/to/results` to select an output root. See
[output selection](#output-selection-and-scheduling) for reuse and scheduling.

### Configuration reference

Each TOML selects one harness and model. `effort` selects one condition; `efforts`
expands distinct values into separate conditions. Accepted effort names are
`low`, `medium`, `high`, `xhigh`, `max`, `ultra` and `off`; both fields together,
an empty selection and any other name, including `"default"`, are rejected. The
selected harness/model then validates support for the chosen effort; equal effort
names do not imply equal computation.

| Field | Meaning |
| --- | --- |
| `harness`, `model` | Required supported harness and explicit model ID. |
| `effort` or `efforts` | Required reasoning selection from the accepted effort names. |
| `harness_home` | Optional native connection/authentication profile; see [Harnesses](#native-harness-configuration). |
| `tasks` | Distinct task IDs; required without `[dataset]`, otherwise an optional subset. |
| `concurrency` | Required positive integer limiting simultaneous case/repetition sessions. |
| `repetitions` | Required positive integer of independent solves for every selected task. |
| `name` | Optional configuration name; defaults to the filename stem. |
| `[dataset]` | Explicit Dataset source and row selection. |
| `pricing_file` or `[pricing]` | Optional explicit [model price snapshot](#pricing); use one source. |
| `[recovery]` | Optional overrides of [recovery defaults](#recovery-settings). |
| `[scheme]` | Optional declared [participant tools](#participant-tool-schemes) or [custom controller](#custom-controllers). |
| `results_data` | Optional [local archive](#automatic-indexing-and-recovery) directory, relative to the configuration file. |
| `archive_objects` | Optional shared compressed object directory, relative to the configuration file. Storage location is not part of the model condition. |

#### Static Dataset inputs

`[dataset]` requires exactly one of `source` and `source_env`. The former is a
local directory or Dataset repository ID; the latter names a process environment
variable containing that source. Additional fields are:

| Field | Default | Behavior |
| --- | --- | --- |
| `name` | `"core"` | `core` filters `in_core = true`; `all` selects the complete corpus. These are runner selections, not repository configuration names. |
| `split` | `"test"` | Split bound to the Dataset's canonical table. |
| `revision` | Source default | Pins a repository revision; the resolved commit is recorded. |
| `local_files_only` | `false` | Uses cached repository data without downloading. |

The native `data.parquet` table indexes case and PDK paths/digests. Core tasks use
ascending `core_order` where declared; otherwise table order is retained. An
explicit `tasks` list filters the selection and sets dispatch order. Every ID
must belong to the selected rows. Dataset loading snapshots declared inputs in
memory and never creates a prepared case or edits the source contract.

A repository ID records the resolved snapshot commit. A local directory records
the `HEAD` commit only when the directory is the top level of its own Git
repository; a directory inside another repository, or outside Git, records a
null commit. Each case also records the digests of its index row, `case.toml`,
declared inputs, PDK manifest and every file that manifest references.
Continuation and replacement compare local Datasets by these digests, so a
commit elsewhere in an enclosing repository does not block them, while a
changed case, input or PDK file does.

`--dataset`, `--revision` and `--offline` override configured source settings
before row selection. `--dataset` retains the configured `name`, `split` and task
subset. HF owns downloaded snapshots and authentication; Bench separately owns
PDK and derived [resource caches](tools.md#resource-caches).

#### Paths and environment variables

CLI paths and environment variables resolve from the command's working
directory. Paths in a TOML configuration (Dataset sources, `harness_home`,
`pricing_file`, `results_data`, `archive_objects` and declared scheme files)
resolve from that configuration's directory. Commands do not search parent directories for `.env` files.

Explicit CLI arguments override environment-backed defaults; process variables
override an explicitly selected dotenv file; application defaults apply last.
Commands use the variables exported in your shell. If you use uv, you can load an
environment file explicitly:

```bash
uv run --env-file /protected/iclayout.env python -m benchmarking.run \
  --config experiment.toml --dry-run
```

`UV_ENV_FILE` selects the file for subsequent `uv run` commands. `--env-file`
overrides that selection and `--no-env-file` disables loading. Direct Python
commands use already exported variables. `ICLAYOUT_BENCH_IMAGE` and
`ICLAYOUT_BENCH_OUTPUT` supply defaults for `--image` and `--output`; a nonempty
output requires one condition. Native provider credentials stay on the harness
host; containers receive only declared resource settings and approved EDA license
access. The runtime filters unrelated inherited session/provider overrides.

### Multiple conditions and repetitions

To compare efforts, replace `effort = "medium"` in the first configuration with
`efforts = ["high", "xhigh"]`, using levels supported by that model. Run it without
`--output`:

```bash
python -m benchmarking.run \
  --config experiment.toml --dry-run
python -m benchmarking.run \
  --config experiment.toml
```

Several `--config` files or shell wildcards are supported. Conditions execute in
order. Within one condition, each completed task/repetition frees a concurrency
slot for the next queued item. Conditions do not multiply that cap. The runner
neither randomizes trials nor controls provider-side nondeterminism.

A matrix uses `[defaults]` and named `[[runs]]` entries. For example, save
`comparison.toml`:

```toml
[defaults]
harness = "codex"
model = "your-model-id"
effort = "medium"
tasks = ["freepdk45.nangate45-pdk.NAND2_X1"]
concurrency = 1
repetitions = 3

[[runs]]
name = "baseline"

[[runs]]
name = "higher-effort"
effort = "high"
```

```bash
python -m benchmarking.run \
  --matrix comparison.toml --dataset /path/to/dataset --dry-run
```

Matrix defaults merge shallowly. Each run's nested scheme/recovery declaration
replaces that whole default table. See [tool comparisons](#participant-tool-schemes)
for adding a library, MCP server or solver image.

### Output selection and scheduling

Omitting `--output` creates fresh timestamped runs. For one configured effort,
results use `results/<config-stem>/<task-id>/<timestamp>/`; multiple efforts add
an effort directory, and matrices add the run name. [Results](#output-layout)
defines the complete layout.

`--output` explicitly selects one condition root and requires exactly one resolved
condition. It reuses each selected task's latest run: finished cases are skipped,
selected unfinished cases require `--resume`, and new cases receive fresh runs.
Changed conditions for existing tasks require a fresh output root. Reusing a root
can extend task selection and change concurrency while preserving existing task
conditions and repetition counts.

`--case` accepts full IDs or unique final components within the configured
selection. Repeat it for multiple cases. Unknown or ambiguous names fail before
sessions start. `--repetitions` and `--concurrency` override positive integer
settings for this invocation. Check overrides with `--dry-run` first.

For a long single-condition batch:

```bash
python -m benchmarking.run \
  --config experiment.toml \
  --output results/my-batch --detach
python -m benchmarking.run --status --output results/my-batch
```

Use a configuration containing one effort for this command. `--detach` returns a
PID/start identity and log location; workers continue independently of the launch
terminal. Inspect `.scheduler/runner.log`, `owner.json` and `events.jsonl` for
progress. [Recovery](#failure-recovery) explains shutdown, resumed scheduling and
collection without model calls.

<a id="solve-budget-and-process-checks"></a>

### Solve budget

The case's positive `[task].hours` is authoritative. Participant configuration and
service CLI cannot override it. Each repetition receives its own budget; a
continuation keeps the original deadline. Model calls, provider retries, HTTP
waits, EDA work and downtime all consume that budget.
[Session budgets](#session-budgets) describes command draining and settlement
after the deadline; [custom controllers](#custom-controllers) describes process checks.

### Standalone evaluation

Inspect a supplied case or evaluate your own candidate without a model:

```bash
python -m benchmarking.evaluation task \
  /path/to/dataset/tasks/freepdk45/nangate45-pdk/cases/NAND2_X1/case.toml
python -m benchmarking.evaluation evaluate \
  /path/to/dataset/tasks/freepdk45/nangate45-pdk/cases/NAND2_X1/case.toml \
  /path/to/candidate.gds --output results/candidate-check
```

Use a new evaluation output directory. The case's embedded toolchain is used
unless `--toolchain` is supplied; a case without embedded bindings requires that
option. `characterize` measures an explicit source circuit using an explicit
toolchain. Declared case resource profiles are prepared in the shared cache;
no prepared directories from the Dataset author are required. Select another
tool image with `--image` or `ICLAYOUT_BENCH_IMAGE`. Delivered Datasets are
sufficient for participant runs and candidate evaluation.

## Harness configuration

Each native harness runs a vendor CLI that you install and sign in to separately.
Set up its profile first; [shared native isolation](#shared-native-isolation)
describes what the launched CLI can see.

### Native harness configuration

Set `harness_home` in an experiment TOML or matrix row to select a native
configuration and authentication directory explicitly:

```toml
harness = "codex"
harness_home = "subscription"
model = "your-model-id"
efforts = ["medium"]
tasks = ["your-case-id"]
concurrency = 1
repetitions = 1
```

Relative homes resolve from the experiment TOML or matrix directory, regardless
of the launch working directory. Each condition can select a different home in
the same invocation. The directory and the native configuration file must exist;
an explicit selection never falls back to the caller's default home. Authenticate
the chosen directory with the vendor CLI before running. Omitting `harness_home`
selects connection/authentication from the caller's native profile; the launched
process still uses the shared isolation policy. This field applies
to native harnesses; a [custom `command`](#custom-controllers) owns its declared
launch configuration.

| Harness | Home variable used for the selected directory | Required native configuration |
| --- | --- | --- |
| `codex` | `CODEX_HOME` | `config.toml` |
| `claude-code` | `CLAUDE_CONFIG_DIR` | `settings.json` |
| `dsh` | `DSH_HOME` | `settings.yaml` |
| `kimi-code` | `KIMI_CODE_HOME` | `config.toml` |
| `zcode` | `ZCODE_DATA_BASE_DIR` and an isolated child process home | `config.json` |

The shared launcher selects the directory and stages file-backed credentials;
each adapter resolves its vendor's connection format and prepares an isolated
invocation. The model, effort and reviewed tool configuration remain experiment
conditions. Do not archive the native home with the experiment TOML: it contains
credentials and may contain login diagnostics or other native state. Paths and
declared environment variable names can enter local conditions; credential values
remain private and are redacted from exported traces. A dry run verifies local
configuration, not token validity, provider access or available quota.

Model and effort are mandatory experiment conditions. They override the selected
CLI's settings for this invocation without editing user settings files. Dry-run
and `conditions.json` record the requested/resolved selection. Provider-effective
reasoning remains unknown unless independently observed; equal effort names do
not establish equal computation across providers.

Custom provider deployments requiring
other CLI-specific settings may need an adapter extension. The selected adapter
validates model and effort capabilities before dispatch.

#### Codex

To keep benchmark credentials in a dedicated profile, create the directory with a
`config.toml` that selects file credential storage, then sign in with that
`CODEX_HOME`:

```bash
mkdir -p /absolute/path/to/codex-profile
printf 'cli_auth_credentials_store = "file"\n' > /absolute/path/to/codex-profile/config.toml
CODEX_HOME=/absolute/path/to/codex-profile codex login
```

`codex login --with-api-key` reads an API key from stdin instead. Bench then reads
the native `auth.json` from that directory; set `harness_home` to it.

An explicit Codex home accepts connection settings only: `model_provider`,
`model_providers`, `cli_auth_credentials_store`, `forced_login_method`,
`forced_chatgpt_workspace_id` and `chatgpt_base_url`. File credential storage is
required. Use `forced_login_method = "chatgpt"` or `"api"` with the corresponding
native `auth.json`; sign in with the chosen `CODEX_HOME`. A custom provider can
instead use its declared `env_key` or `env_http_headers` references from the
existing process/dotenv entry point. Supported provider fields are `name`,
`base_url`, `env_key`, `env_http_headers`, `wire_api`, `requires_openai_auth`,
`request_max_retries`, `stream_max_retries`, `stream_idle_timeout_ms` and
`supports_websockets`. Inline bearer tokens, static headers and command-backed
authentication helpers are not accepted in this connection configuration.
Endpoints must be HTTP(S) URLs without embedded credentials, query parameters or
fragments. Unrelated inherited OpenAI/Codex authentication and endpoint overrides
are removed; explicitly declared environment references remain available.
The adapter passes approved connection settings as CLI overrides while retaining
`--ignore-user-config` and `--ignore-rules`. Model, effort, hooks, skills, plugins
and MCP configuration do not belong in this native connection file.

Bench configures noninteractive approval for the declared MCP tools and starts
Codex with `--sandbox workspace-write` in its per-attempt host working directory.
Native host execution tools remain disabled; layout operations run through MCP
in the isolated EDA workspace. These settings also apply to continuation; MCP
permission fields are not experiment TOML options.

#### Claude Code and DSH

To use a dedicated Claude profile, create the directory with a `settings.json`
and sign in with that `CLAUDE_CONFIG_DIR`:

```bash
mkdir -p /absolute/path/to/claude-profile
printf '{}\n' > /absolute/path/to/claude-profile/settings.json
CLAUDE_CONFIG_DIR=/absolute/path/to/claude-profile claude auth login
```

`claude auth login` uses a Claude subscription by default; set `harness_home` to
the directory.

An explicit Claude home uses its `settings.json` provider environment or key
helper, or its native `.credentials.json`. Inherited Anthropic/Claude provider
settings do not select a different authentication method.

Proxy variables come from the launching process. To reach a provider directly
while a proxy is set, list its hosts in the profile's `env.NO_PROXY`:

```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "https://provider.example",
    "ANTHROPIC_AUTH_TOKEN": "YOUR_TOKEN",
    "NO_PROXY": "provider.example"
  }
}
```

Bench adds these hosts to the inherited `NO_PROXY`/`no_proxy` exceptions for
the isolated invocation and rejects an empty declaration.

Claude Code runs in `bypassPermissions` mode with its built-in tools disabled
and only the declared MCP servers configured, so MCP calls need no approval.

Claude Code reports provider HTTP 403 responses as authentication failures. A
403 whose API error text says quota is insufficient, exhausted or exceeded counts
as exhausted quota instead; other 403 responses remain authentication failures.

DSH is the DeepSeek Harness `dsh` CLI, which boots plugin-bundle profiles; Bench
runs its `headless` profile and requires headless `--json` and `--session-id`
support (0.2.0-rc.2 or newer). DSH composes its native headless configuration
with the selected `DSH_HOME`; its credential store and native `.env` fallback
come from that directory.
DSH runs with the headless profile and native tool execution; no interactive mode
selection is needed. Bench retains the required execution plugins while disabling
host tools and unrelated MCP servers.
See [Kimi Code](#kimi-code) and [ZCode](#zcode) for their model and provider declarations.

#### Kimi Code

Authenticate with `kimi login` and configure the desired model alias before
running `harness = "kimi-code"`. Set `model` to an alias in your Kimi configuration
and specify an effort listed in the model's effective `support_efforts`.
Unsupported efforts are rejected before dispatch. This harness uses Kimi Code's
`kimi -p` interface.

Bench reuses the selected Kimi login and its native OAuth refreshes across cases.
Provider `api_key_env` is also supported. Each attempt has its own conversation
and exposes only the evaluation MCP and explicitly declared scheme servers;
personal hooks, plugins, skills and unrelated MCP servers are excluded.
Deleting a completed attempt's private runtime does not remove the managed login.

Configure Kimi's native transient-failure retry limit in the selected home's
`config.toml`:

```toml
[loop_control]
max_attempts_per_step = 10
```

This is the total number of attempts per native step, including the initial
attempt: `10` permits up to nine retries. The default is `10`; an explicit value
must be a positive integer. Kimi applies the same limit to transient connection
errors, timeouts, rate limits and provider overload within the running CLI.
Bench passes only this `loop_control` field into the isolated configuration and
records it as `native_max_attempts_per_step` in resolved/frozen conditions.
Inherited `KIMI_*` environment overrides are removed; changing the profile's
native attempt limit cannot silently change an existing continuation.

This native limit is independent of the experiment TOML's
`[recovery].network_resumes` and `capacity_resumes`. Those settings count
additional CLI launches after a failed process exits, excluding the first
launch. For example, native `max_attempts_per_step = 10` and framework
`capacity_resumes = 5` allow Kimi's own per-step retries first, then up to five
same-session CLI continuations after eligible terminal failures. Successful
native retries consume no framework continuation count.

Same-session continuation is enabled by default for checkpointed local sessions;
see [Recovery](#failure-recovery). Kimi session state,
wire records and diagnostic logs are retained under `native/kimi/` and in the
observation export's `native-traces.zip`. Configuration and credential stores are
excluded, and known initial/refreshed credentials are redacted.

#### ZCode

Select `harness = "zcode"`, an explicit `harness_home`, a `provider/model`
reference and an effort declared by that model. The selected directory contains
`config.json` with connection settings. API authentication is the default:

```json
{
  "provider": {
    "team": {
      "kind": "anthropic",
      "options": {
        "baseURL": "https://provider.example/api",
        "apiKeyEnv": "TEAM_MODEL_KEY"
      },
      "models": {
        "your-model-id": {
          "reasoning": {"levels": ["high"], "defaultLevel": "high"}
        }
      }
    }
  }
}
```

Use `model = "team/your-model-id"` in the experiment TOML. Supported provider
kinds are `anthropic`, `openai-compatible` and `openai`, corresponding to
Messages, Chat Completions and Responses. Supply the API root rather than the
final operation URL. `apiKeyEnv` is an adapter-resolved environment reference;
its value comes from the existing process/dotenv entry point. Native inline
`options.apiKey` is also supported in a protected profile. Choose one credential
source. No default-home credential import is performed.

For a native BigModel or Z.AI Individual Coding Plan subscription, use ZCode
0.17 or newer and Node.js on the host. Create a separate profile and log in there:

```bash
ZCODE_DATA_BASE_DIR=/absolute/path/to/subscription \
  zcode login bigmodel --no-browser
```

Use `zcode login zai --no-browser` for Z.AI. Complete the browser authorization;
the native CLI writes its encrypted credentials under the profile's
`.zcode/v2/`. Then save the following as the profile's top-level `config.json`:

```json
{
  "auth_method": "subscription",
  "provider": {
    "account:bigmodel-individual-coding-plan": {
      "kind": "anthropic",
      "options": {"baseURL": "https://open.bigmodel.cn/api/anthropic"},
      "models": {
        "GLM-5.3": {"reasoning": {"levels": ["high"], "defaultLevel": "high"}}
      }
    }
  }
}
```

Select `model = "account:bigmodel-individual-coding-plan/GLM-5.3"` and this
`harness_home` in the experiment TOML. Z.AI uses
`account:zai-individual-coding-plan` and `https://api.z.ai/api/anthropic`.
Subscription profiles accept these official endpoints without API key overrides
and require native OAuth authentication for the selected account. Team plans
and manual Coding Plan keys are not OAuth subscription profiles; manual keys
can use the API configuration above.

Bench retains the native managed credential directory and its locking/atomic
refresh behavior across cases. Personal model selection, runtime configuration,
conversations and tools remain isolated per attempt. The login's native cipher
context is preserved when isolating the process home; an existing
`ZCODE_CREDENTIAL_SECRET`, if used to log in, must remain available through the
selected process/environment-file entry point. Account or credential-directory
changes are rejected during continuation. Dry-run reads local credentials but
does not log in, refresh tokens, call a model or start a service. Known initial
and refreshed credential values are redacted from exported traces.

An optional `network` object in the selected profile accepts native `httpProxy`
and `noProxy` strings. Use an HTTP(S) proxy URL without credentials, for example
`"network": {"httpProxy": "http://127.0.0.1:7890", "noProxy": "localhost,127.0.0.1"}`.
These connection settings are recorded with the condition and copied into each
isolated native configuration. ZCode model requests do not automatically use the
shell's generic `HTTP_PROXY`/`HTTPS_PROXY`; inherited `ZCODE_*` overrides remain
filtered, so configure the proxy in the selected profile.

Declared reasoning levels must also be supported by the installed ZCode runtime
and selected model. Bench uses the selected profile for isolated invocations and
leaves its connection files unchanged. Unrelated inherited ZCode/provider
authentication and endpoint overrides do not replace that profile.

Only declared MCP servers are available; personal plugins, skills, hooks, memory,
subagents and native host tools are disabled. Calls are noninteractive.
Native model-I/O and JSONL diagnostics are retained under `native/zcode/` with
credential redaction. Same-session continuation follows [Recovery](#failure-recovery).
Provider codes `1308` and `1310` count as exhausted quota even when reported as
HTTP 429.

### Credential lifecycle

Native invocation state lives inside the run's `.runtime/`. Codex, Claude and DSH
reuse authentication during continuation. With explicit `harness_home`, refreshed
credentials can be written back when the selected source credentials have not
changed. Kimi uses its shared managed login; ZCode uses the selected API profile
or shared native OAuth store for subscription authentication.
API environment values remain runtime-only.

Stop experiments using a profile before logging in again or switching accounts.
Model/provider selection, credential storage paths and recorded conditions must
remain compatible with [continuation](#failure-recovery).

Terminal export redacts known initial and refreshed credentials, retains selected
native diagnostics and removes the private runtime home. Configuration and
credential stores are excluded from exported native traces. Arbitrary generated
text still requires review before transfer.

### Shared native isolation

Every registered harness, including `command`, runs through the same Linux
Bubblewrap (`bwrap`) filesystem allowlist. Install Bubblewrap on the participant
host. Missing or unusable isolation fails the launch; there is no direct-host
fallback. This policy applies to initial launches and continuations.

The native CLI sees system runtime files, its installed program dependencies,
the selected Python environment and its private attempt directory. Host homes,
project ancestors, other runs and undeclared files are absent. HOME, XDG
directories and the passwd home refer to private storage. Only selected provider
settings, transport settings, scoped session variables and explicitly declared
command variables survive; arbitrary inherited environment variables do not.
Each adapter declares its native environment and any shared credential directories
needed for authentication refresh. The common launcher validates those directories
and mounts only the selected stores; profile settings and histories stay private.
Skills bundled with the harness distribution may initialize in its private home.
External user/project skills, rules, memories and plugins are not copied or
mounted. Additional professional knowledge must be explicitly declared as a
participant tool resource. Vendor-specific tool and discovery switches remain
additional restrictions inside the common filesystem policy.

Reviewed MCP servers run outside the native CLI namespace. The CLI receives
per-attempt stdio relays, not access to the server's host files. MCP servers keep
their declared files/environment and scoped session access. Native model
connections retain networking; this policy isolates filesystem discovery, not
model-provider traffic or the implementation of a reviewed MCP server. Solver EDA
operations remain in the separately isolated EDA workspace.

For a launcher whose additional program dependencies are outside its installation,
declare only those read-only files or package directories in
`scheme.runtime_paths`. Do not expose a home or project root. The generic
launcher does not infer dependencies by opening arbitrary host directories.
`native/isolation.json` in terminal evidence records the configured policy,
program paths, environment names and MCP server names, without credential values.

### Participant tool schemes

Include `scheme.instructions` only when a participant tool or experimental
procedure needs additional usage guidance. Task requirements, acceptance rules and the solver workflow belong in
`problem.md`. Omit the field when no extra guidance is needed, and omit `[scheme]`
entirely when there are no participant customizations. Tool/image/launch fields
can be declared without instructions.

Reusable participant methods can own a separate scheme TOML. Select it from an
experiment configuration or a matrix run:

```toml
[scheme]
source = "methods/with-memory.toml"
```

The source file contains scheme fields directly, such as `instructions` and
`[mcp.layout]`, without an outer `[scheme]` table. Its relative executable,
asset and runtime paths resolve from that file's directory. Fields declared
beside `source` override source fields; MCP entries merge by server name, with
each local server declaration replacing that server in full and resolving paths
from the experiment TOML. Sources cannot include another source and execute no
configuration code. The runner expands the scheme before freezing the condition:
instructions, launch arguments, executable identity and declared file digests
are retained independently of the source path or later source edits. Participant
methods maintain their own instructions and reviewed resource inventories;
Bench only resolves the generic declaration.

To compare `Codex + model` with `Codex + A + model`, keep the Dataset case,
model, effort, repetitions and trusted toolchain fixed. Declare two schemes in
one matrix. Save the following as `contrast.toml`, after installing A as a stdio
MCP server and placing its script and dependency lock beside this TOML:

```toml
[defaults]
harness = "codex"
model = "your-model-id"
effort = "medium"
tasks = ["freepdk45.OpenRAM.cell_6t"]
concurrency = 1
repetitions = 1

[[runs]]
name = "baseline"

[[runs]]
name = "with-a"
[runs.scheme]
instructions = "Use tool A to construct the layout; submit through layout MCP."
[runs.scheme.mcp.a]
command = ["python", "a_server.py"]
files = ["a_server.py", "requirements.lock"]
env_vars = []
```

Inspect the conditions, then run the comparison:

```bash
python -m benchmarking.run --matrix contrast.toml \
  --dataset lizhangmai/ICLayout-Bench --dry-run
python -m benchmarking.run --matrix contrast.toml \
  --dataset lizhangmai/ICLayout-Bench
```

Install A and its dependencies before running. Matrix defaults are shallow: each
run's `scheme` is a complete declaration, not a partial merge. Conditions execute
in listed order; this runner does not randomize trials or control provider-side
nondeterminism.

For A implemented as a Python library or CLI, install it in a derived solver
image instead of adding an MCP server. Set `scheme.solver_image` to the immutable
`sha256:...` ID returned by `docker image inspect --format '{{.Id}}' YOUR_IMAGE`.
Install fixed versions during the image build, then use `scheme.instructions`
to explain imports or commands. The same image can contain A for both conditions
if the experiment deliberately measures enabling its use; record that choice.
`--image` selects the default local solver image and is resolved to an immutable
ID before dispatch. Each scheme may override it. The Dataset case's trusted
EDA images/resources and the independent evaluator remain unchanged.

**Never put credentials in argv or TOML;** name their environment variables in
`env_vars`. Each MCP server declaration accepts:

| Field | Meaning |
| --- | --- |
| `command` | Required argv list. Arguments equal to declared filenames resolve from the asset directory; other arguments are passed literally. |
| `files` | Required list of config-relative scripts and dependency locks. Executable and declared file bytes are checked before/after launch. |
| `env_vars` | Optional names of runtime variables. |
| `files_root` | Optional reviewed asset directory relative to the TOML (default: the TOML directory). Only explicitly listed files are included, without discovering other files below that directory. |

Declare the files needed to identify A; dependency locks record intent but do not
attest every installed host dependency. Use a pinned image when a complete runtime
identity is needed. The `layout` server uses the bundled bridge unless explicitly
declared in `scheme.mcp.layout`.
MCP servers also receive `ICLAYOUT_BENCH_TOOL_FILES`, a JSON map of their declared
absolute file paths to SHA-256 values, for restricting resource-serving tools.
It contains declarations, not credentials or access to arbitrary host paths.
MCP servers receive the scoped session environment so they can use the Bench
HTTP client. No creation credential is forwarded. Native host shell tools remain
disabled; Python/CLI tools installed in the solver run through layout MCP.

`ICLAYOUT_BENCH_TOOL_ARTIFACTS` names an absolute, persistent host directory shared
by the participant's tool processes. In managed experiments it is
`tool-artifacts/` inside the task/repetition result directory, outside `.runtime`.
Tools use their own subdirectory for databases, checkpoints and call journals;
the directory does not grant access to other tasks or evaluator-private data.
Terminal exports list these files as participant-produced attachments and retain
their original file layout so native readers can open them after runtime cleanup.
Keep credentials and private launcher state in their existing private locations.
Standalone launchers may select this directory in the participant environment;
otherwise it defaults to `tool-artifacts/` below their participant output.

Schemes do not change the condition path: distinguish them by configuration file
name or matrix run name. Changed declared tools, instructions or images cannot
reuse an old case.
Archive comparisons distinguish schemes while matching the service's evaluator
identity, limits and evaluation mode. Result records include the scheme name and
digest so consumers can distinguish tool configurations.
Unknown usage stays unknown, and adding tools grants no new time or repetitions.

#### Explicit layout MCP adapters

To wrap the normal layout tools with participant-side memory or instrumentation,
declare `scheme.mcp.layout` using the same `command`, `files` and `env_vars`
format as every other MCP server:

```toml
[scheme.mcp.layout]
command = ["python", "-m", "participant_layout_adapter"]
files = ["requirements.lock"]
env_vars = []
```

The adapter replaces the participant-facing `layout` MCP process. Omitting it
uses the bundled bridge. Its launch and declared files enter the participant
condition identity and are checked before and after execution. Native adapters
keep their normal host-tool restrictions and MCP approval policy.

A delegating adapter can launch `python -I -m benchmarking.participants.mcp`
as its upstream stdio server. Preserve its original tool responses and label any
added history or summaries as participant-derived. Record only this session's
allowed inputs, workspace files and public feedback. The scoped HTTP service
continues to enforce workspace operations, candidate freezing and solve budgets;
the independent evaluator and final scores remain authoritative.

### Custom controllers

For an existing control program, select `harness = "command"` and declare:

```toml
[scheme]
version = "my-controller-1"
[scheme.launch]
command = ["python", "controller.py"]
files = ["controller.py", "requirements.lock"]
env_vars = ["MODEL_API_KEY"]
```

`[scheme.launch]` uses the same `command`, `files`, `env_vars` and `files_root`
fields as an MCP server declaration in [participant tool schemes](#participant-tool-schemes).

The process receives only the original problem document on stdin. Environment variables
`ICLAYOUT_BENCH_ENDPOINT`, `ICLAYOUT_BENCH_TOKEN` and `ICLAYOUT_BENCH_SESSION`
provide scoped HTTP access; `ICLAYOUT_BENCH_TASK_FILE` points to session metadata,
`ICLAYOUT_BENCH_MCP_CONFIG` to the private MCP config,
`ICLAYOUT_BENCH_INSTRUCTIONS_FILE` to optional experiment-declared `scheme.instructions` (empty when absent), and
`ICLAYOUT_BENCH_MODEL` / `ICLAYOUT_BENCH_EFFORT` record requested settings.
`ICLAYOUT_BENCH_TOOL_ARTIFACTS` provides the persistent tool output directory shared
with the declared MCP servers.
The command starts in a fresh private directory. A container/remote launcher
must explicitly forward these inputs and preserve its own version identity.

The original `problem.md` owns the solver goals, optimization workflow and
completion criteria, following the shared [problem structure](tasks.md#problem-statement-structure).
The runner adds no general solver instructions. Native MCP clients receive only
explicit `scheme.instructions` in the MCP initialization result's `instructions`
field; tool descriptions are independent of the scheme and describe their own
calls. Read `/protocol/task.json` in the EDA workspace for the compact solver
manifest and `/protocol/harness.json` for capabilities, budget and available
helper commands; the full evaluation plan is held by the framework.

Use `check` when `process-feedback` is advertised. It evaluates the current GDS
with the final plan and returns job verdicts and candidate measurements without a
score. Each job's native files are readable under
[`/checks/check-N`](architecture.md#check-files) in the EDA workspace.
It consumes solve time and creates no submission. `execute` and `check` may return
`running`; poll their execution IDs until terminal and drained, or cancel them.
Only one workspace operation can run at a time. Submit the declared output
explicitly after checking. [Protocol](architecture.md#process-feedback) defines
pagination, candidate snapshots and result semantics.

To report model usage, print one JSON object per line on stdout with
`"type": "model.usage"`. Its `usage` object may contain `input_tokens`,
`uncached_input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`,
`output_tokens`, `reasoning_output_tokens` and `cost`; optional top-level
`request_id`, `model`, `elapsed_seconds`, `started_at` (Unix seconds or ISO 8601
with a time zone) and `currency` (default `USD`) describe the request. Without
these records, usage remains unknown.

The runner follows the service's [budget policy](#session-budgets), captures stdout/stderr, cleans up
its process group and collects the terminal result. Same-session continuation is
unavailable for custom commands; their recovery defaults already disable it, and
enabling `resume_session`, `network_resumes` or `capacity_resumes` is rejected.

<a id="failures-retry-ownership-and-recovery"></a>

## Failure recovery

### Choose the operation

| Situation | Operation | Effect |
| --- | --- | --- |
| Inspect progress | `--status --output ROOT` | Read scheduling state without configuration, login or service calls. |
| Stop a batch | `--stop --output ROOT` | Shut down recorded workers and local services; retain logs and recovery files. |
| Continue unfinished work | Original config/input arguments plus `--resume --output ROOT` | Observe surviving workers, recover permitted sessions and dispatch pending cases. |
| Export an interrupted session | `--collect-only --output ROOT` | Settle and export without launching a model or starting pending cases. |
| Start a replacement solve | Original config/input arguments plus `--replace-unfinished --output ROOT --case ID` | Create a new attempt and budget while retaining the earlier attempt. |

`ROOT` is the condition root containing task/timestamp directories, not an
individual timestamp directory. Use a local filesystem with reliable locks and
atomic rename. Preserve the entire unfinished case, including `.runtime/`.

### Continue a batch

Use the same Bench version and original configuration:

```bash
python -m benchmarking.run \
  --config experiment.toml \
  --output results/my-batch --resume --detach
```

Reuse the original TOML, Dataset arguments, images and conditions.
Finished slots are skipped. Surviving workers retain their leases and deadlines;
the coordinator observes them and dispatches pending work as slots become free.
Workers outside a `--case` subset still count toward the concurrency cap.
At resume, waiting sessions with future recorded deadlines take priority,
earliest deadline first. Other slots retain their relative order. The service
enforces the original deadline and checks continuation eligibility.

An interrupted native launch can continue with a recorded native conversation,
an active recoverable service session and remaining budget. Missing tool replies
and uncertain requests do not prevent continuation. The resumed Agent inspects
status, existing execution IDs and workspace files before deciding whether to
poll, cancel or issue another operation. A service execution may remain active
throughout continuation.

The framework does not inspect whether a tool reply entered the Agent's context
and does not replay tool calls when relaunching the Agent or its MCP bridge.
Each new Agent call receives a new operation key. HTTP transport retries within
that call preserve its original key and body. Request/result evidence remains in
the tool journal, including requests whose outcome could not be observed.
The service continues to enforce execution concurrency, paths and budgets.

Continuation validates resolved conditions, framework release, Dataset inputs
([by content](#static-dataset-inputs) for local directories), CLI version,
native storage and frozen launch settings. Repetitions
remain independent solves; continuation is another launch inside the same attempt.
All waits, human repair and downtime consume the original deadline.
Local service logs identify changed limits, framework revision, evaluator or
solver resources when a checkpoint fails these checks. Moving the cache alone
preserves the identity of resources prepared from the same pinned inputs.

#### Local workspace checkpoints

Supported native harnesses enable `resume_session` by default. Their isolated
local services checkpoint workspace bytes and matching HTTP state after file
writes and command completion. Restart restores the committed checkpoint with
the same session ID, scoped token, accepted candidate, image and deadline.
Changes after the checkpoint are rolled back; interrupted executions become
errors and are never automatically replayed. `/tmp` and live processes are
transient. Unchanged workspaces reuse the committed archive.

Checkpoint scanning and compression have an independent 300-second total budget
and a 60-second no-progress budget, declared in `limits.checkpoint`. Recovery
archives use gzip level 1. The complete writable workspace, including generated
logs, remains recoverable; inputs and resources mounted elsewhere are not copied.
These waits consume elapsed time and never renew the original solve deadline.

Command completion remains `running` until its checkpoint commits. Recoverable
file writes return a pending receipt; `Client.write` waits for its durable result
through the request-status route. Status and cancellation stay available while
checkpoint I/O runs; new workspace mutations return a busy conflict. A checkpoint
failure retains the previous archive and exposes a structured recovery failure.
Read-only diagnostics, cancellation and controlled closure remain available;
already accepted candidates can still finish independent evaluation.
A case without an accepted candidate remains suspended with its recovery files
even after controlled service closure. Inspect or replace that attempt; explicit
`--collect-only` can commit its terminal infrastructure-error export. A closed
session is not made resumable by retaining its diagnostic checkpoint.

Sessions without checkpoints cannot gain them retroactively. External solver
runtimes with writable mounts or network side effects do not support workspace
recovery. Missing or expired service records cannot be recovered as a new
solve through `--resume`.

### Automatic retries and continuation

| Harness | Same-session continuation | Network continuation | Capacity/rate-limit continuation |
| --- | --- | --- | --- |
| Codex, Claude Code, Kimi Code, ZCode | Enabled | Up to 5 additional launches | Up to 5 additional launches |
| DSH | Enabled | Up to 5 additional launches | Disabled |
| Custom command | Disabled | Disabled | Disabled |

HTTP transport retries apply to every experiment harness. The runner makes three
total attempts by default, retrying transport loss and explicitly retryable HTTP
503 responses with the same mutation key/body. A generic `Client` outside the
runner defaults to one attempt. Native model/provider retries happen inside
each CLI invocation and do not increment `network_resumes` or `capacity_resumes`.
Kimi's native per-step limit is configured in its selected home; see
[Kimi Code](#kimi-code). Automatic continuation begins only after the failed native process has stopped;
it does not replay individual model requests or tool operations.

Network continuation requires recognized transient connection failures and
`resume_session = true`. Capacity continuation handles recognized provider
overload; recognized transient rate limits share that counter and additionally
require `resume_session`. Authentication, exhausted account quota, process
signals and unknown/mixed failures do not authorize an
automatic relaunch. A successful native exit does not trigger continuation.
Adapters classify native evidence; generated assistant prose is not evidence.
Exhausted quota also blocks new dispatch for the affected harness/profile.
Already running cases continue; quota reset does not automatically restart the batch.

Network and capacity waits grow exponentially with up to 20% positive jitter,
bounded by their respective caps. A native `retry_after` is a minimum wait;
a hint above the cap or beyond remaining time ends automatic continuation.
The runtime rechecks service state, remaining budget and the persisted native
conversation before relaunch. Missing native history is reported as
`native_session_missing`; tool-delivery uncertainty does not stop relaunch.

Codex reconnect notices for workspace routing discovery failures are cleared
when the same turn completes and the CLI exits successfully. A terminal routing
failure can use the network continuation policy.

Rate-limit and network interruptions retain active sessions when continuation
is enabled, including after retries are exhausted. An accepted submission is
settled when the CLI exits successfully or the solve budget expires. Once the
service starts judging, the runner waits for the independent result and keeps
any harness failure in the evidence. Exhausted overload handling follows normal
settlement. Two consecutively collected capacity/rate-limit interruptions pause
new dispatch for the same harness/provider/model. Running cases continue; other
conditions are unaffected. A case without these interruptions resets the count.

#### Recovery settings

Omit `[recovery]` to use the defaults above. Explicit values override only their
own fields; unsupported capabilities are rejected before dispatch.

| Setting | Default | Accepted values / meaning |
| --- | --- | --- |
| `http_attempts` | 3 | 1–10, including the initial request. |
| `backoff_seconds` | 1 | 0–60 seconds, initial HTTP retry delay. |
| `max_backoff_seconds` | 8 | 0–60 seconds, HTTP delay cap. |
| `resume_session` | By harness | Boolean; disabling it also disables network continuation and local checkpoints. |
| `network_resumes` | 5 or 0 by harness | 0–10 additional CLI launches after eligible network-failure exits; excludes the initial launch and native retries. |
| `network_backoff_seconds` | 30 | 0–3600 seconds. |
| `network_max_backoff_seconds` | 300 | 0–3600 seconds, at least the initial network delay. |
| `capacity_resumes` | 5 or 0 by harness | 0–10 additional CLI launches after eligible overload/rate-limit exits; excludes the initial launch and native retries. |
| `capacity_backoff_seconds` | 30 | 0–3600 seconds. |
| `capacity_max_backoff_seconds` | 300 | 0–3600 seconds, at least the initial capacity delay. |
| `capacity_cooldown_seconds` | 300 | 0–3600 seconds; zero disables the dispatch pause. |

For example:

```toml
[recovery]
http_attempts = 5
network_resumes = 8
```

HTTP `Retry-After` beyond the configured cap stops automatic retry. Service
`budget_exhausted` is a solve-budget response, distinct from provider rate limits.
No continuation renews a solve budget or adds a repetition.

### Stop and inspect

```bash
python -m benchmarking.run --status --output results/my-batch
python -m benchmarking.run --stop --output results/my-batch
```

Stop uses recorded PID/start identities and normal shutdown, then terminates
remaining owned trees after its shutdown allowance (up to 60 seconds per tree).
It also finds workers retained after coordinator exit. Stopping preserves evidence
and the original deadline; later continuation still requires a viable session.
Repeated stops leave exited owners alone.

Session and EDA job containers have an independent host cleanup process. It
owns container creation and removes the container when its caller closes the
private lifetime pipe or exits, including an abrupt host-process kill during
creation. The container's existing execution and cancellation protocol is preserved.
Committed submissions and durable checkpoints remain in the result directory.

Inspect historical containers by their explicit IDs, then remove the selected
containers when their owning sessions have ended:

```bash
python -m benchmarking.execution cleanup --container CONTAINER_ID
python -m benchmarking.execution cleanup --container CONTAINER_ID --apply
```

Repeat `--container` for multiple IDs. Inspection is the default; `--apply`
removes only the selected containers. This command does not prune images or
volumes, select containers by image age, or alter retained run evidence.

`.scheduler/` records coordinator ownership, dispatch, adoption, completion and
cooldowns. Case summaries and `execution.capacity_recovery` /
`execution.network_recovery` retain failure history and continuation outcomes.
`agent.jsonl` retains native launches in order after credential redaction.

### Collect interrupted sessions without model calls

After the case worker and native process exit:

```bash
python -m benchmarking.run \
  --collect-only --output results/my-batch --case NAND2_X1
```

Omit `--case` to collect all recorded started cases. Configuration and harness
installation are unnecessary. Collection acquires selected case leases, validates
recorded session/task/condition identity, drains existing executions and closes
while retaining the last accepted candidate. It does not submit mutable workspace
output, replay commands, reset deadlines or start pending cases. Live owners block
collection. When the runner disappears during a launch without a recorded
cause, continuation or collection reports the session failure category
`runner_interrupted`. The independent evaluator verdict and score remain
unchanged, including a possible `no_submission` verdict.

Collection can use a newer framework release because it only settles the
original session and preserves its identities. A missing local service is
reported rather than replaced. Failed close/export retains `.runtime/` for retry;
verified terminal export commits before runtime cleanup.

### Replace unfinished attempts

After collecting a running/finalizing session, explicitly replace selected pending,
blocked or suspended cases:

```bash
python -m benchmarking.run \
  --config experiment.toml \
  --output results/my-batch --case NAND2_X1 --replace-unfinished
```

Finished cases cannot be replaced. Model, effort, Dataset inputs, image and
repetitions must match. Repaired framework/CLI versions and recovery settings
are recorded on the new attempt. Prior attempts keep their candidates, traces,
failures and original price snapshots; pending cases keep unused plans. An
interrupted replacement move completes when the same command is repeated.

### Session budgets

Each session's solve deadline comes from the case's [solve budget](#solve-budget).
The HTTP service freezes the solve, command and settlement budgets when creating
a session. Independent final judging has no automatic time limit:

| Phase | Budget and allowed work |
| --- | --- |
| `solving` | The case's solve deadline; new commands, checks and writes are allowed. |
| `draining` | Only an already-started command/check continues. No automatic command or EDA deadline; an explicitly requested timeout is honored. |
| `settling` | 60 seconds after solve expiry or the last command's end, whichever is later, for reading, final submission and close. No new optimization work. |
| `evaluating` | Independent final judging; no automatic EDA or collection deadline. |

Polling, retries and reconnection never renew the solve, command or settlement
deadlines. A command started before solve expiry may finish after expiry.
Feedback and final judging do not impose individual backend timeouts. Feedback
retains an explicitly requested enclosing command deadline; by default both feedback
and final judging wait for EDA completion. Model processes are still stopped at
service expiry after any active command has drained and settlement has ended.
Late submission and elapsed overrun are recorded.
The service retains the last accepted candidate when the workspace closes.
[Lifecycle and budgets](architecture.md#lifecycle-and-budgets) defines the protocol.

### Settlement and failure interpretation

After a participant stops, the runner drains already-started service executions,
then closes while retaining the last participant-accepted snapshot. It never
submits mutable workspace output or replaces an explicit submission. Draining uses
the active command's remaining budget and persists its absolute expiry in the
finalization journal. Final collection follows the service's evaluation deadline,
independently of solve time. Repeated polls do not reset either allowance.
When draining times out, the runner still requests close, preserving the accepted
receipt and execution journal. After a confirmed close it continues collecting
the final evaluation; the drain timeout remains diagnostic evidence and does not
replace the evaluator's verdict or score. A pending final evaluation raises a
collection error and retains the session for explicit recovery; it does not
invent a verdict or score. Cleanup never launches or replays an execution.
`finalization.json` records execution offsets, submission outcome and independent
settlement/close errors; drained logs use `finalization-<execution-id>.log`.

If the service has already entered evaluation or a terminal state, the runner
collects that result without closing the workspace again. A `session_closed`
response during close is accepted only after a status read confirms that
transition; other close failures retain their recovery evidence.

Harness interruption, settlement failure and evaluator verdict remain separate.
Failures carry a `scope`: `session` isolates one case, `provider` blocks tasks using
the same native profile/provider, and `runtime` blocks the affected local runtime.
A local checkpoint timeout is session-scoped and does not stop other cases. Known
shared storage failures such as a full or read-only results filesystem stop
runtime dispatch. Other local service failures stay isolated to their case.
Error or incomplete observations remain
unknown in analysis. Preserve original evidence when repairing an environment;
[Results](#results-and-analysis) defines terminal retention and usage across attempts.

<a id="execution-control"></a>

### Active executions

From a process that has the run's scoped session environment, you can query or
cancel an existing execution. The runner sets `ICLAYOUT_BENCH_ENDPOINT`,
`ICLAYOUT_BENCH_TOKEN` and `ICLAYOUT_BENCH_SESSION` for the participant process,
including custom commands and declared MCP servers; the token is otherwise kept
only in the run's private `.runtime/` state. To settle from a shell instead, use
[`--collect-only`](#collect-interrupted-sessions-without-model-calls).

```bash
python -m benchmarking.client poll EXECUTION_ID --offset 0
python -m benchmarking.client cancel EXECUTION_ID --key IDEMPOTENCY_KEY
```

`--key` is a request key you choose; reuse it when retrying the same cancellation.

These commands use the existing service session without launching a model or
starting another solve. Polling/cancellation follow the [HTTP contract](architecture.md#process-feedback).

<a id="result-storage-and-presentation"></a>

## Results and analysis

### Output layout

Default experiment invocations create fresh timestamped task runs:

| Selection | Condition root |
| --- | --- |
| One effort in a config | `results/<config-stem>/` |
| Multiple efforts in a config | `results/<config-stem>/<effort>/` |
| Matrix run | `results/<matrix-stem>/<run-name>/` |

Each condition contains `<full-task-id>/<YYYYMMDD-HHMMSS-microseconds>/`.
Timestamps use local time; unsafe path characters are percent-escaped. Explicit
`--output` selects a condition root verbatim and requires one condition. Declared
schemes do not change these paths; result records carry the scheme name and digest.

A completed local task run contains:

```text
results/my-condition/
  .scheduler/                  # coordinator ownership and scheduling events
  freepdk45.nangate45-pdk.NAND2_X1/20261022-120000-123456/
    result.json                # identity, state, evaluation, execution, model_usage
    final.gds                  # exact scored candidate, when available locally
    layout.png                 # optional preview
    agent.jsonl                # native launches in order, known secrets redacted
    native/                    # selected native histories and diagnostics
    tool-artifacts/            # participant-tool databases, checkpoints and journals
    evaluation/                # plan, measurements, logs and diagnostic outputs
    worker-events.jsonl        # worker lifecycle, when available
    service-http.jsonl         # operation/status/timing, when available
    service-lifecycle.jsonl    # local service lifecycle, when available
    service-launch.jsonl       # startup/exit, when available
    .case.lock                 # concurrent owner exclusion
```

With multiple repetitions, the timestamped task directory contains
`repetition-N/` directories with the same files. The case lock stays at the run
root. Retain the configuration and Bench version when reproducing an experiment.
There is no condition-wide result index: `.scheduler/` records ownership and
dispatch, while each task/repetition retains its own result.

Unfinished runs keep `.runtime/`, including private session tokens, native
credentials and workspace recovery state. Terminal export validates and commits
artifacts and `result.json` atomically before removing runtime data. Failed export
keeps that recovery source. Original and replacement attempts retain separate
candidate/check evidence under `attempts/`; collection and replacement follow
[Recovery](#failure-recovery).

`evaluation/report.json` retains job measurements and relevant text diagnostics;
waveforms and native databases remain separate files. Non-UTF-8 logs remain
byte-exact attachments. The compact export retains task/candidate/condition
bindings and the tool image locator, rather than a full provenance archive.
Known credentials are redacted; arbitrary generated text requires review
before transfer. Compact exports do not provide post-export tamper detection.

Keep results outside disposable build/cache storage and back them up. Prepared
resources are rebuildable; experiment evidence and checkpoints are persistent.

### Read a run

| Field | Interpretation |
| --- | --- |
| `identity` | Recorded task, condition, implementation and input bindings. |
| `state`, `summary` | Participant lifecycle and compact outcome. |
| `evaluation` | Independent service verdict, candidate, score and metrics. |
| `execution` | Harness duration, failures and recovery history. |
| `model_usage` | Participant-reported native tokens, timing, costs and coverage. |
| `attempts` | Retained evidence for explicitly replaced attempts. |
| `files`, `image` | Retained artifact paths and optional preview metadata. |

Harness exit, evaluator verdict, settlement and preview success are separate
facts. Preserve the recorded score and evaluation mode when importing or
transferring results. A completed physical/functional rejection can score zero;
an unavailable measurement or infrastructure error remains unknown. The
[task contract](tasks.md#evaluation) owns these rules.

`evaluation.termination` retains the service's solve termination reason. A
`budget_exhausted` or `agent_error` termination gives the run a zero score even
when its accepted candidate passes independent evaluation. The candidate quality
score remains in `evaluation/report.json`; exports and imports preserve both
scores and validate their relationship using the recorded termination.

<a id="model-speed-and-cost"></a>

### Model usage and cost

`model_usage` is marked `participant_reported` and uses native harness evidence.
The independent service normally cannot observe model usage, so its
`evaluation.usage` remains null. Those nulls do not erase recorded native usage.

| Field | Meaning |
| --- | --- |
| `tokens.input_tokens` | Total input, including uncached input, cache reads and cache writes. |
| `tokens.uncached_input_tokens` | Input excluding both cache categories. |
| `tokens.cached_input_tokens`, `tokens.cache_write_input_tokens` | Cache-read and cache-write counts. |
| `tokens.output_tokens` | Generated output tokens. |
| `tokens.reasoning_output_tokens` | Reasoning subset when supplied natively; never added to output again. |
| `requests` | Per-request records with available usage, timing, source and cost. |
| `cost`, `currency`, `cost_source` | Task cost and its recorded basis. |
| `pricing` | Frozen selected model price table, when configured. |
| `coverage` | Known/missing record counts for each measured field. |
| `aggregation` | `sum_known`: aggregate the available observations; inspect coverage for missing usage. |
| `api_seconds`, `wall_seconds` | Native API duration and separate participant runtime. |

Missing per-request counts, native timing or prices remain unknown. Aggregate
token counts, costs and durations sum the available observations, so one missing
request does not erase recorded usage from other requests. `coverage` retains
the known/missing counts; an aggregate with missing observations is a recorded
subtotal, not a complete measurement. A field with no observations remains null.
Failed requests with recorded usage remain included; DSH transport-only failures
without usage or generated content contribute zero and stay in failure history.
Replaced attempts contribute their original usage and prices; missing attempts
remain counted in `missing_attempts` without erasing known attempt subtotals.

Cost prefers a valid native amount, including a genuine zero, unless the explicit
price table sets `prefer_reported_cost = false`. Otherwise native token counts
are multiplied by the configured rates. `cost_source` distinguishes `provider`,
`harness_reported`, `api_token_pricing` and combined `mixed` costs.
Subscription-equivalent API costs and actual subscription invoices are separate
quantities.

#### Pricing

Declare `[pricing]` in the experiment TOML, with rates per 1,000,000 tokens:

```toml
[pricing]
currency = "USD"
source = "https://provider.example/pricing"
as_of = "2026-10-01"
input_per_million = 2.0
cache_read_per_million = 0.2
cache_write_per_million = 2.5
output_per_million = 10.0
```

The numbers and source above are placeholders: supply the selected model's
reviewed rates, HTTPS source and date. Cache-write rates are the complete charge
for those tokens. The cost calculation is:

```text
cost = (uncached_input * input_rate + cached_input * cache_read_rate
        + cache_write_input * cache_write_rate + output * output_rate) / 1_000_000
```

To share rates, replace `[pricing]` with top-level
`pricing_file = "prices.toml"`. The file contains one or more
`[models."exact-model-id"]` tables with the same fields. The configured model
must match a table key. Optional `aliases` identifies equivalent request model
IDs. The file resolves relative to the experiment TOML and is read only through
that explicit reference, independently of `harness_home`.

The selected table is frozen in the condition and attempt. Changes apply to new
runs; resume and replacement inside an existing run retain its prices.

| Optional pricing field | Behavior |
| --- | --- |
| `prefer_reported_cost = false` | Use configured rates even when a native amount is available. |
| `long_context_threshold` and `[pricing.long_context]` | Select four alternative rates above a request's input threshold. |
| `peak_utc_hours`, `off_peak_dates`, `[pricing.off_peak]` | Select time-dependent rates by request timestamp; weekends and listed dates are off-peak. |
| `[pricing.models."other-model"]` | Explicit rates for an auxiliary model. |

Context/time tiers require request-scoped input counts/timestamps. Missing tier
evidence leaves costs unknown. Unknown auxiliary models do not inherit the main
model's rates. Each rate override supplies the four rate fields; auxiliary model
tables also require the applicable metadata.

### Structured analysis

Analyze explicitly selected files without model calls:

```bash
python -m benchmarking.analyze \
  /path/to/run-a/result.json /path/to/run-b/result.json \
  --output results/new-analysis
```

Use a new output directory. Participant exports and HTTP service results must be
analyzed separately; each invocation accepts one format. A collection with a
`results` array is also accepted.

| Input format | Output files |
| --- | --- |
| Participant `result.json` | `results.json`, `runs.csv`, `summary.json`, `manifest.json`. |
| HTTP service result | `results.json`, `manifest.json`; nonempty results also produce `runs.csv` and `tasks.csv`. |

Participant CSV records native tokens, `cost_per_task`, currency, cost source,
API duration and wall duration, together with aggregation and missing-record
counts. `summary.json` retains request coverage and missing attempts alongside
condition-level usage/cost coverage. Complete totals require all selected
measurements; currencies remain separate. Service analysis groups scores by task/version, condition, tools,
limits and evaluation mode. It reports known/missing counts and sample standard
deviation; a lone sample has no sample standard deviation. Error or incomplete
scores remain missing. Output consists of structured data for consumers to render.

### Saved layout images

Local terminal exports retain the scored `final.gds` and an optional `layout.png`.
Rendering reads that frozen candidate and records the top cell, dimensions and
renderer identity separately from evaluation.

Regenerate missing previews using the recorded image, or select an explicit
compatible rendering image:

```bash
python -m benchmarking.layout_preview results/my-condition
python -m benchmarking.layout_preview results/my-condition --image IMAGE
```

Complete previews are reused. Image rendering uses KLayout with full hierarchy,
a white background, proportional framing and a 4096-pixel long edge at 2x
supersampling. Colors are a display convention. Commercial native rendering can
instead use `--pdk /path/to/pdk.toml`, selecting declared Virtuoso/Custom Compiler
modules and the installed Ghostscript rasterizer. It renders a fresh native
library, omits labels and records native/rasterizer identities. Rendering failure
remains an optional presentation error and cannot change a score.

On failure, `result.json` records `image.status = "error"`, the exception type and
an `image.diagnostics` relative path under `layout-preview-errors/`. The referenced
JSON artifact retains the exception message and traceback, tool exit code and
reason, and available renderer logs (including GDS parser output). Subprocess
startup, timeout and rasterizer failures also retain captured stdout/stderr.
The console prints the diagnostic path alongside the retry command.

Diagnostics redact credential/license values from the environment, common secret
assignments and authorization headers, and replace absolute directories with a
path marker while keeping filenames. Each text field is limited to 64 KiB,
preserving its beginning and end with a truncation marker. Diagnostic files have
mode `0600` and appear in the result's artifact list for import.
Each failure gets an immutable artifact; retries retain earlier diagnostics,
including after a successful preview. If diagnostics cannot be written, the image
status records `diagnostics_error_type` instead of a file reference.

### Evidence retention

Terminal archives preserve identities, original scores and measurements, observed
model traces and usage, every check's candidate and exact available participant
reply, and final evaluation evidence. Task inputs and evaluation plans are frozen
with the result. Raw text and waveform attachments are separate files, never
unbounded inline JSON strings.

Only ordinary process checks with explicit functional success and successful job
and metric states may omit full waveforms, verbose successful-tool logs and
temporary native databases. Rejections, tool errors, ambiguous checks and final
evaluations retain their original attachments. Omitted attachments are explicitly
identified as `successful_process_check`; they cannot be independently remeasured
after collection. Their recorded measurements, candidate, report and reply remain.

Large retained files use lossless Zstandard objects. `.retained/manifest.json`
maps their original logical paths to uncompressed SHA-256 identities and records
intentional omissions. The archive contains local object files, so copying one
archive does not require a shared external store. A result scope's `.objects/`
pool deduplicates identical compressed objects using hard links. Final GDS and PNG
files and the native files under `tool-artifacts/` remain directly readable.
Read other archived attachments through
`benchmarking.files.read_file`; direct filesystem existence checks do not describe
the availability of compressed evidence. Result import uses this same reader.

Terminal export applies this retention automatically. It does not invoke models
or EDA, change recorded scores, or upgrade the result's verification level. Native
credential homes and active recovery state remain outside the archived file set.
Verify a terminal run's compressed evidence without changing it:

```bash
python -m benchmarking.results.retention /path/to/terminal-run --verify
```

### Result archive

Evidence exports inline valid UTF-8 text. Native logs with non-UTF-8 or mixed
encodings remain separate byte-exact files referenced by the report; exporting
them does not change measurements or scores. Service evidence attachment validates
all staged artifacts before publishing them and commits the manifest last.
Optional preview failures remain separate from evaluation and attachment status.

Use the optional archive to import results, query records and generate structured
comparison or presentation data. The `benchmarking.results` CLI imports, indexes
and verifies results; comparison data comes from the Python interface
`benchmarking.results.ResultStore(...).comparison(...)`. Graphical browsing and
publication require a separate application.

For offline archive processing, install `iclayout-bench[results]`. The importer
accepts `participant-result` exports and terminal `layout-http` results. It
preserves recorded evaluation modes; importing a local run does not certify it.
A protocol-only import has no inferred CLI, effort, timing or local candidate.

```bash
python -m benchmarking.results --data results/archive \
  import /path/to/participant/results --experiment my-experiment
python -m benchmarking.results --data results/archive \
  catalog --dataset /path/to/dataset
```

These optional commands create `results/archive/`; no results ship with the package.

`layout` caps each metric at quality 1 before aggregation with explicit task
weights, giving a maximum of 100. Result imports require this single score
contract; reports and comparisons use the recorded 0–100 values.

#### Comparisons

Comparison data keeps task version, tool identity, budget, evaluation mode and
score method separate. Conditions distinguish model, harness, CLI, effort and
recorded prompt/configuration identities. Task/condition records include all
repetitions, measured counts, failures and missing scores. An error remains
unknown, not zero. Overall means use equally weighted, fully measured common task
contexts; coverage and the common-task count remain visible. Unknown scoring
methods form separate contexts.
Planned but unexecuted tasks from runner schedules appear as `Not run`; only
automatic indexing records a schedule, so manual imports list imported runs only.
Planned conditions retain their participant-tool scheme and resolved effort, including
schemes with no completed run yet.
Missing provenance is not inferred from directory names.

#### Task presentations and interactive layouts

`catalog` reads **the full Dataset commit recorded in each result**, using the supplied
Dataset repository as a resource. A local Git repository must retain those
Dataset Git objects; a repository ID resolves the recorded Dataset snapshot.
It verifies the netlist's declared digest and, when present, the recorded task
digest. Missing revisions or mismatched task definitions are reported as
unavailable rather than matched to today's circuit.

The catalog attaches the authoritative SPICE/CDL netlist, source metadata and
available collection license/notice files. It preserves netlist bytes without
requiring a schematic renderer or interpreting device syntax for presentation.
These materials remain outside solver inputs. Catalog import never edits case
definitions, changes task identity or regenerates schematic drawings.

Generating optional interactive geometry requires KLayout in the Python
environment running the command:

```bash
python -m benchmarking.results \
  --data results/archive geometry
```

The generated data includes layers, physical coordinates, hierarchy-flattened
polygons and labels for platform presentation. Extraction has a 200,000-shape limit; larger candidates retain
their PNG and downloadable GDS. This bounds browser work rather than silently
truncating geometry. KLayout DRC reports can supply top-cell marker overlays.
Hierarchical markers without transforms remain in the report and are counted as
not overlaid.

#### Automatic indexing and recovery

Set `results_data = "results/archive"` in an experiment TOML, add
`--results-data results/archive` to `benchmarking.run`, or set
`ICLAYOUT_BENCH_RESULTS_DATA` to the archive directory. The command-line/environment
setting overrides the TOML setting. A relative TOML path resolves from the
configuration's directory; command-line and environment paths resolve from the
invocation directory. This storage setting is excluded from frozen experiment conditions. This requires the optional
`results` dependencies. Once a terminal export is committed, the runner enqueues its
path and experiment schedule, imports it, then removes the outbox entry. Existing
completed cases are also indexed on skip. An indexing failure does not alter the
verdict or repeat a model call. If the archive disk is unavailable, the terminal
export itself remains the retry source.

```bash
python -m benchmarking.results --data results/archive retry
python -m benchmarking.results --data results/archive verify
```

`retry` consumes durable pending entries without starting models. Keep source
exports until pending entries have been delivered. `verify` checks every registered
artifact's bytes against its stored digest. A repeated identical import is a no-op;
a changed run identity or immutable attachment fails. Explicit `import
--reevaluation` retains a new evaluation revision; the newest revision is selected
by default and previous revisions remain accessible. It cannot replace a run's
candidate or task identity. Derived presentation artifacts may be regenerated
without changing any score.

Participant results retain task, candidate and condition hashes. Unknown usage
stays null; CLI-reported usage never becomes service-observed usage.
Automatic indexing writes only to the selected local archive and uploads nothing.

#### Storage, deployment and backup

SQLite metadata resides in `results.sqlite3`; `objects/<prefix>/<sha256>` contains
copied attachments. Source directories may be moved after successful import. Keep
the database and objects together outside disposable `build/` storage. SQLite uses
WAL and short transactions on a local disk; do not put its WAL database on a shared
network filesystem. Stop archive readers and indexing writers before copying the
entire archive (including pending entries and SQLite sidecars). Restore into a new
directory and run `verify` before using it.

For PostgreSQL, install `iclayout-bench[results,postgres]`, provision an empty database,
and set `ICLAYOUT_BENCH_DATABASE_URL` to a SQLAlchemy `postgresql+psycopg` URL. Use the
same `--data` attachment root for all processes. The archive creates missing tables from the current definitions
when it opens; existing columns are not automatically transformed. SQLite and PostgreSQL use the same result model; moving
existing SQL contents between backends is not an automatic database conversion.
Reimport original exports into the target database, then regenerate presentations.
Back up PostgreSQL and its associated object directory as one quiescent snapshot.
