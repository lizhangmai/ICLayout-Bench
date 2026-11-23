# Task Contract and Scoring

This reference defines the files and fields accepted by the engine, how submitted
layouts are evaluated, and how scores and result states are interpreted. Read
[how a submission is scored](#task-scoring) to interpret an experiment; use
[authoring a task](#authoring-a-task) and [qualification](#qualification) when
supplying your own Dataset. Terms such as witness, qualification and settlement
are defined in [architecture terms](architecture.md#terms), and the operator role
in [system roles](architecture.md#system-roles-and-boundaries).

- [Task files](#task-design)
- [How a submission is scored](#task-scoring): gates, formula, run outcomes and
  [evaluation results](#evaluation)
- [Authoring a task](#authoring-a-task): problem statements, scoring rules, the
  [configuration reference](#task-configuration) and [input isolation](#input-isolation)
- [Qualification](#qualification)

See [running](running.md) for commands, [tools](tools.md) for PDK/backend setup,
and [qualification](#qualification) for the verification API.

<a id="task-design"></a>

## Task files

The package loads an explicit Dataset directory or HF Dataset snapshot; it bundles
no tasks. Cases use `tasks/<pdk>/<collection>/cases/<case>/case.toml`; stable IDs
come from that file, independently of directory names. The hierarchy identifies
PDK and collection, with shared process declarations at `tasks/<pdk>/pdk.toml`.

| File | Engine interpretation | Participant access |
| --- | --- | --- |
| `case.toml` | Identity, task settings, input digests and tool bindings | Normalized task fields through the runtime protocol |
| `problem.md` | Complete written requirements | When declared as `inputs.description` |
| `materials/` | Netlists, testbenches and other assets | Only declared `task.inputs` |
| `reference/` (author verification snapshots only) | Witness material for explicit author verification | Absent from public and private task deliveries |

Reference layouts and qualification evidence remain with the authors. Delivered
case contracts omit reference assets and `qualification.reference`; evaluating a
participant candidate requires only the declared task inputs and tool resources.

The native `data.parquet` table indexes every case. Its boolean `in_core` comes from
`case.toml`; the engine uses it for explicit core selection and supplies no built-in
membership or selection policy. Table loading is documented in
[running](running.md#static-dataset-inputs); Dataset maintainers own index generation.
Optional `core_order` is a positive integer on a core case. When used, every core
case must declare a unique value. The core reader dispatches in ascending order;
datasets without this field use their table order. The complete table
remains sorted by stable ID. `in_core` and `core_order` only select and order
cases; they do not change task requirements or scoring.

`[origin].url` supplies attribution. Optional `[presentation]` fields `category`
and `summary` must be nonempty strings; they support browsing and do not alter
requirements or scoring. Case-specific explanations belong in `problem.md`.

<a id="task-scoring"></a>
<a id="scoring"></a>

## How a submission is scored

Hard gates decide whether a candidate is valid; the score then measures the
quality of a valid candidate from its declared metrics and area.

### Validity gates

Artifact, DRC, named-interface LVS, prescribed parasitic extraction, hard geometry
and electrical requirements must pass. A completed rejection, including an
unusable candidate extraction, scores zero. Missing, nonfinite, wrong-unit or
unusable source measurements produce an unknown (`null`) score. An independently
established physical rejection remains zero if an unrelated tool errors.
Physical-only and characterization runs do not produce benchmark scores.

The candidate must produce a complete, electrically consistent extracted netlist
usable by the declared post-layout simulations. Use check/report feedback to
repair and resubmit within the solve budget. Qualification establishes
feasibility of the prescribed flow; a participant's claim that a rejection is
caused by the tool does not waive the gate or change the score.

### Score formula

The only scoring method is `layout`. Electrical quality uses declared engineering targets,
with source simulation under the same conditions retained as evidence. Without
an explicit target, the source value is the quality anchor. Area uses a declared
target footprint. A score of 100 requires every positive-weight metric to attain its target.
Each metric is capped at quality 1 before aggregation, so scores cannot exceed 100. A feasible reference layout need not attain 100.

```text
q_area = area_target / candidate_functional_area
q_i = worst source-paired quality for metric i
c_i = min(1, q_i)
S = 100 * G * product(c_i ** w_i)  # positive weights, including area
```

`G` is the gate factor: 1 when every gate, job and requirement passes, 0 after
any completed rejection, and `null` (unknown score) when an evaluation error
prevents a judgment. Reports also include `E` and `Q` components. `E` is the
weighted geometric mean of capped electrical qualities, normalized by total
electrical weight. `Q` is the capped area quality `min(1, q_area)`.

### Electrical quality

Each scored observation `x` is paired with a source observation `b` through the
metric's `baseline` field. Pre-layout characterization runs during case design
and records frozen source measurements in `task.evaluation.pre_layout`. It records source
job definitions, finite measurements with units, input digests, backend identity
and the source report digest. Candidate evaluation runs only the post-layout
jobs in `task.evaluation.jobs`, using extracted candidate circuits. Baselines
come from the frozen task, never from candidate report jobs.

A metric may declare `quality_target = { value = ..., rationale = "..." }`.
Its finite value, in the metric's unit, replaces `b` in the normalization formulas
below for every paired condition. Source measurements and pairing checks remain
required and are reported separately. This target changes the continuous score
only; it does not introduce an acceptance cutoff. When omitted, each condition
uses its own source value.

| Normalization | Quality q | Use |
| --- | --- | --- |
| `ratio`, maximize | `(x+s)/(b+s)` | Positive gain, bandwidth and other increasing benefits |
| `ratio`, minimize | `(b+s)/(x+s)` | Delay, power and other decreasing costs |
| `saturating_ratio`, minimize | `2*(b+s)/(b+x+2*s)` | Nonnegative errors with diminishing returns; equal observations score 1, improvements approach 2 |
| `db20` | `10^((x-b)/20)` for maximize; inverse for minimize | Amplitude gain or rejection in dB; never divide dB values |
| `target` | `1/(1+abs(x-b)/s)` | Preserve a bias, signed transfer or intended operating point |
| `degradation` | `s/(s+max(0, x-b))` for minimize; `s/(s+max(0, b-x))` for maximize | Penalize directional loss against a physical quality budget |

For ratios, `scale=s` is an optional positive numerical floor; its default is
zero. Both values must be nonnegative and the denominator positive. Error
metrics that can reach zero require a floor. For `target`, a positive `scale`
is required and defines the physical size of a deviation from the quality anchor.
`db20` does not accept a scale. These scales normalize quality; they are not
acceptance tolerances.

`degradation` requires minimize/maximize direction and a positive `scale` in the
observation's unit. Matching or improving the quality anchor scores 1; a loss
equal to the scale scores 0.5. Authors declare and explain the physical budget
per metric, for example 2 ps of additional interconnect delay or 1 dB of lost
rejection. Signed, zero and dB observations are supported without dividing their
values. Each condition retains its paired source anchor (or the explicit
`quality_target`), and the metric uses the worst normalized quality. This is a
continuous objective; the budget introduces no functional rejection.

`saturating_ratio` requires minimizing nonnegative observations and a positive
`scale` in the metric's units. It is equivalent to `2*r/(1+r)` for
`r=(b+s)/(x+s)`; it bounds both the improvement reward and the penalty relative
to the unbounded ratio. Apply the normalization to each source/candidate pair
before selecting its worst quality.

A metric's quality is the worst of its paired observations, regardless of its
summary `aggregation`. Scored metrics are grouped into three dimensions:

| Dimension | Measurements |
| --- | --- |
| `response` | Transfer, timing and stability |
| `bias` | Operating points |
| `supply` | Power |

Weights are declared for each source-paired metric and for area. They are finite,
nonnegative and sum to one (absolute tolerance `1e-9`); the evaluator normalizes
roundoff in that sum. At least one electrical metric must have positive weight.
Every metric is checked in every required condition, including zero-weight
metrics. A zero quality with positive weight makes the score zero; a zero-weight
metric contributes no quality but still requires valid evidence and passing bounds.

A larger weight gives stronger relative influence among remaining shortfalls.
Exceeding a target earns no additional credit; functional bounds separately
determine validity. Cross-task coefficients do not affect an individual task score.

Dimensions organize report summaries; moving a metric between dimensions does not
change its weight. Each dimension is summarized like `E`, using its own positive
weights; a dimension with no positive weight is `null`.
Functional-only checks and unpaired diagnostics add no quality points. `target`
quality cannot exceed one; raw directional and area qualities can, but their
credited factors stop at one. Exceeding one target cannot compensate for missing
another target. Improvements beyond a target remain visible as raw measurements.

### Area

Functional area is the bounding rectangle of the included devices, wells,
contacts and routing. Each task lists included layers and annotation exclusions.
The positive `area_target` is frozen in the task contract and independent of
submissions. Its derivation belongs in the task's `problem.md`; the engine does
not infer a minimum footprint from the circuit type. It is a soft scoring target:
`area_target / candidate_functional_area` is retained as raw quality and capped
at one for scoring. Exceeding the target footprint does not fail the task by
itself. Declare a separate hard geometry limit when the application imposes one.

<a id="run-outcomes"></a>

### Run outcomes

A session result reports one terminal `outcome`; its `score` also applies the
solve `termination`:

| Outcome | Run score |
| --- | --- |
| `pass` | The candidate's layout score |
| `fail` | 0: a completed rejection |
| `no_submission` | 0: no accepted candidate |
| `error` | `null`: evaluation could not judge the candidate |

A `budget_exhausted` or `agent_error` termination scores 0 even when the accepted
candidate passes; a session not closed before its settlement window ends
terminates as `budget_exhausted`. An `infrastructure_error` termination leaves
the score unknown (`null`). The independent evaluation report keeps the
candidate's own quality score.

### Score reports

Reports include the raw source/candidate observations, metric qualities,
weights, dimension summaries, area and `G/E/Q` components. `metrics` retains raw
worst-condition qualities; `credited_metrics` contains their capped scoring factors.
`area.Q` retains the raw area ratio and `area.credited_quality` its capped factor.
`E`, `Q` and dimension summaries use capped factors. The score envelope uses
`method="layout"`, `reference=100` and `maximum=100`.
Conclusive zero scores use the same envelope. Evaluation errors remain unknown.
Result imports accept only this 0–100 score contract. The task definition and
evaluator digests bind each result to its scoring configuration.

<a id="evaluation"></a>

### Evaluation results

Evaluation uses an immutable submitted GDS with trusted task materials and a
read-only PDK view. It does not use the participant's writable directory or
credentials. Physical checks precede extraction and post-layout simulation.

```text
physical_valid = artifact_ok ∧ drc_pass ∧ lvs_pass ∧ all hard constraint gates pass
task_success = physical_valid ∧ all declared requirements pass ∧ required post-layout complete
```

| Step status | Meaning |
| --- | --- |
| `passed` | The step completed and met its requirements |
| `failed` | A check, prescribed candidate extraction or measurement did not meet an acceptance requirement |
| `error` | An execution, configuration or report-integrity problem prevented a valid judgment |
| `blocked` | A prerequisite did not pass |

Reports store `physical_valid`, `specs_pass` and `task_success` separately.
Unknown or inapplicable values are `null`. `task_success` is also `null` for
physical-only and characterization runs. DRC/LVS success establishes physical
validity within the selected rules; task success additionally requires the
specified geometry and electrical behavior. Neither is full manufacturing signoff.

Trusted backends explicitly distinguish completed candidate rejections (`failed`)
from inability to judge (`error`). Explicit native rejection of malformed submitted
GDS records or GDS precision incompatible with the declared layout precision is a
candidate rejection, even when the tool exits nonzero before producing DRC/LVS
summaries. A nonzero exit alone does not establish a rejection. Execution,
cleanup, license and crash failures within that invocation remain errors.
A readable native extraction that violates the
prescribed interface or physical completeness requirements is a rejection. A
completed simulation that explicitly reports no required response event is also
a rejection. This includes a complete, valid sampled waveform with too few
prescribed cycles or missing required crossing events inside the declared window.
Both score zero, even when the native diagnostic uses the word
"error". Retain those diagnostics without rewriting their contents.

Crashes, infrastructure execution/cleanup failures, invalid task configuration,
malformed reports, unexplained missing/ambiguous measurements and unexpected
adapter exceptions remain `error`. The runner does not convert extraction errors
to rejections by excluding recognized infrastructure diagnostics. A blocked
dependent or unrelated evaluator error does not turn an established rejection
into an unknown score. These statuses describe grading evidence, not proof of
causal responsibility.

For the command and output paths, see [standalone evaluation](running.md#standalone-evaluation).
For witness verification, see [qualification](#qualification).

<a id="interpretation-limits"></a>

#### Interpretation limits

Electrical coverage is limited to each task's declared measurements. Source-paired
quality alone does not establish noise, mismatch, process-corner robustness or
application-level performance. Consult the case's own measurement limits.

Numerical consistency observations check the simulation or measurement setup,
not circuit performance. Their declared metric bounds affect the verdict.
A completed bound violation is a candidate rejection; unusable or unexplained
missing measurement evidence is an evaluation error. Inspect the selected plan,
metric observations and raw job status to distinguish these outcomes; see
[evaluation results](#evaluation).

## Authoring a task

This part is for Dataset authors: writing the problem statement, separating
validity gates from scored quality, and declaring the case configuration.

### Problem statement structure

Declare the complete solver instructions through `inputs.description`, normally
as `problem.md`. Its original text becomes the Agent's initial task prompt.
Include the circuit interface, operating conditions, physical and electrical
requirements, quality objectives, budget, available tools and submission path.
Requirements must be understandable from the declared solver inputs without
access to the private evaluation plan.

For structured rendering, `benchmarking.tasks.documents.parse_task_description`
accepts six nonempty level-two sections in this order. Use level-three headings
for additional detail within a section.

| Heading | Content |
| --- | --- |
| Objective | Circuit function, quality maximization and the role of a feasible baseline |
| Inputs and Interface | Declared files, devices and ordered ports |
| Operating Conditions | Stimuli, loads, corners and measurements |
| Physical Requirements | Artifact, geometry, DRC and LVS requirements |
| Electrical Requirements and Scoring | Functional bounds, quality metrics, weights and rationale |
| Tools and Submission | Prepared resources, solve budget, optimization workflow, stopping criteria and final submission |

The parser returns the original section Markdown under the English section keys.
Missing, duplicate, reordered or empty sections fail explicitly. Example headings
inside fenced code blocks do not delimit sections. This is a presentation
interface: the task loader accepts declared description files independently of
this structure. Executable requirements and scoring come from `case.toml`.

When describing the solver objective, distinguish feasibility from quality:
passing DRC, LVS and required functional checks establishes a valid candidate;
the score measures its quality. Explain how to inspect resources, use available
process checks, compare improvements and submit the best candidate within budget.
Publish the budget, metric weights and quality targets consistently with the
task contract. The runner uses the supplied problem text rather than adding a
general optimization workflow of its own.

<a id="asset-rights"></a>

### Asset rights

Case visibility is declared by `distribution = "public"` or `distribution = "private"`.
Both classifications can be loaded and evaluated locally. The default is
`public` when the field is omitted. This delivery classification does not assert
that a design is unpublished or qualified, and it does not grant rights to any asset.
Source owners must classify cases before delivery; the loader cannot infer
licenses from filenames or tool names. Operator-managed local resources need not
be redistributed with a case.

The engine's MIT license does not relicense supplied materials, PDKs or tools.
Consult their own licenses and notices. Solver materialization is an isolated
input projection, not a redistribution bundle. Dataset maintainers own public-file enumeration, authorization and publication
decisions. Bench reads the explicitly supplied [static Dataset](running.md#static-dataset-inputs).

### Validity and quality

Task qualification establishes that the task has a complete, valid and
reproducible solution under its declared conditions. The reference layout is a
feasibility witness; it need not achieve a high score or the source circuit's
performance. Scores distinguish the quality of valid solutions.

Use hard gates for artifact integrity, DRC, named-interface LVS, prescribed
parasitic extraction, required circuit function and explicit implementation
constraints. For each electrical or geometry
bound, explain what makes a solution outside it invalid or unable to perform the
required function. Frequency response, delay, power, area and precision are scored
objectives by default. A preferred operating point, source-matching tolerance or
application performance budget alone does not justify a hard gate. State and
justify any functional limit separately from its quality target in `problem.md`.
Every problem statement must describe extraction as a mandatory acceptance gate
alongside DRC and LVS.

Classify each measurement before setting thresholds or developing the reference:
validity gate, scored quality, or diagnostic evidence. Keep the required stimuli,
corners and measurements when removing a quality target from the gates; use their
source-paired values to measure degradation. A completed analysis that explicitly
establishes the absence of a required measurement event rejects the candidate;
an unexplained missing scalar or unusable report remains an evaluation error.
Authors must validate that the declared event is required for valid solutions.
A low finite score by itself does not fail qualification.

Negative controls follow the same distinction. Invalid artifacts, connectivity
faults and loss of required function must be rejected. A valid but slower, less
accurate or less efficient candidate should remain valid and receive a lower
quality score. Validate both behaviors. Once a reference proves feasibility and
the measurements and scoring are validated, further reference optimization is
optional rather than a qualification prerequisite.

Declare a necessary functional bound in a metric's explicit `requirement`
table, with `lower` and/or `upper` and a nonempty `rationale` explaining the
loss of function outside the bound. Keep quality in `quality_target`, `baseline`, `normalization`,
`scale` and scoring weights. The same observation may serve both purposes, but
the requirement must have its own functional justification. Neither a zero
weight nor `category = "performance"` disables a requirement.

```toml
# Within a metric: correct response polarity, not an amplitude budget.
requirement = { lower = 0.0, rationale = "A negative response reverses the required output polarity." }
```

Bounds are declared only in `requirement`; top-level metric `lower`/`upper` are
rejected when the plan loads. Use `python -m benchmarking.evaluation qualify audit`
to list requirements, weighted quality and unweighted diagnostics; the audit
validates structure, not the truth of the author's rationale. Review each
rationale against the circuit intent. Do not move an arbitrary performance budget
into `requirement` merely to pass the audit. No minimum score is imposed.

An unavailable measurement, such as a missing crossing in a finite observation
window, is not proof that a performance budget is required.

### Source pairing and quality targets

The `quality_target` rationale explains the circuit-specific quality goal,
independently of the current reference layout. Choose a challenging goal that
the permitted circuit and layout changes can influence. Do not apply an
arbitrary common multiplier to all cases. A target must satisfy any functional
bounds; ratio targets must be nonnegative, and an unscaled `ratio` target must
be positive.

```toml
# Example within a settling-time metric measured in seconds.
quality_target = { value = 2e-9, rationale = "Reserve 2 ns of the 10 ns sample period for settling." }
```

Each baseline pair must use the same operation, parameters and external fixture.
The reserved `netlist` and optional `simulation` input roles identify the source
DUT (the latter may supply a simulation-dialect version). These roles belong
to the evaluator in schematic tasks. Only these source circuit inputs can be replaced by
an extraction-stage SPICE output in a candidate pair. Fixed testbenches, stimuli
and models use their own declared roles and must match exactly.
Changing source inputs invalidates calibration: task loading and evaluation
reject stale input digests before invoking tools. Model/toolchain changes require
review and recalibration of the affected source jobs. Source-only simulations
belong in a standalone `characterization` plan; they are rejected in a
`post_layout` plan.

Frozen source jobs may consume `job:<source-id>:<output>` artifacts produced by
other frozen source jobs. This source-only DAG must be acyclic and rooted in the
declared source circuit; it cannot reference executable candidate jobs. Producers
record `output_sha256` for consumed outputs, and consumers' `input_sha256` must
match. These artifacts are provenance records, not solver inputs or files copied
into candidate execution. For example, source and candidate can independently
calibrate their own circuits before measuring PVT response. Baseline pairing
recursively requires identical producer operations, parameters, output formats
and non-circuit inputs; their selected values may differ. The candidate reruns
its own calibration algorithm and never receives the frozen source selection.

Authors should justify a `saturating_ratio` scale against the required accuracy
or stimulus amplitude, rather than numerical zero avoidance alone. Static offset
and transient recovery should be separate measurements: dynamic recovery is
measured relative to the corresponding steady operating point, so one offset
improvement does not receive repeated rewards in multiple windows.

### Operating-condition coverage and robustness

The evaluation plan tests only the conditions it declares. To measure sensitivity
to a process corner, temperature, supply, load, input slew, initial state or other
operating condition, define an explicit job for that condition and include its
observation in the corresponding metric. Each scored candidate observation must
be paired with a frozen source observation from the same operation, parameters
and external fixture. The metric's quality is then the worst normalized quality
across those pairs. This makes the tested envelope visible and reproducible; it
does not establish behavior outside the declared conditions or model coverage.

Use a functional bound when a circuit must pass at every declared condition.
Additional corners can also contribute to a source-paired quality metric when
degradation within the passing range matters. A dimension label does not itself
measure robustness, and a single nominal observation should not be described as
corner-robust evaluation.

### Metric weights

Each task publishes its weights and their rationale in `problem.md`. The same
values are stored under `[task.evaluation.scoring]`. For example, a delay-focused
comparator can assign 70% to delay, 20% to power and 10% to area:

```toml
[task.evaluation.scoring]
method = "layout"
area_metric = "functional_area"
area_target = 1000.0
rationale = "Delay is the main objective; power and area are secondary costs."

[task.evaluation.scoring.weights]
worst_delay = 0.7
supply_power = 0.2
functional_area = 0.1
```

The example assumes these are the plan's only source-paired metrics. The weight
table must name every source-paired metric and the area metric exactly once;
unpaired diagnostics cannot have weights. The area target and weights for a
particular task come from its configuration, not from this example. Dataset
authors own metric budgets and their rationale.

<a id="task-configuration"></a>

### Configuration reference

A case uses `kind = "layout_case"`, with the executable task under `[task]`.
The loader takes `id`, `title`
and `status` from the outer case into the executable task.
Standalone task files declare those fields directly. The table below
lists the normalized task fields; in a case file, set identity/status at the
outer level and the remaining task settings under `[task]`.

| Field | Meaning |
|---|---|
| `kind` | Executable task: `schematic_to_gds` or `netlist_to_gds`; outer case: `layout_case` |
| `id`, `title`, `family`, `status` | Task identity, display name, statistics family, and `candidate` / `qualified` status |
| `hours` | Positive finite solve time in hours, published in the problem and converted to protocol seconds. Required for serving a task; participants and service CLI cannot override it |
| `coefficient` | Integer from 1 to 10 for cross-task aggregation; defaults to 1 |
| `environment` | Required process and tool configuration identity; the actual run also records image and PDK-view digests |
| `inputs.schematic` | For `schematic_to_gds`, the top-level schematic with `path`, `sha256`, `format`, and the exported target `subcircuit`. Declare each schematic dependency as a separate input or PDK resource. |
| `inputs.netlist` | For `netlist_to_gds`, the circuit source with `path`, `sha256`, and target `subcircuit` |
| `constraints` or `inputs.constraints` | Exactly one: inline structured constraints, or `path` and `sha256` for a separate constraints file |
| `inputs.description` | Original UTF-8 problem document, normally `problem.md`, declaring `path` and `sha256`. Required and nonempty before serving a solve; its text is the initial task prompt |
| `inputs.license` | Optional license file declaring `path` and `sha256` |
| `evaluation` or `inputs.evaluation` | Optional evaluation plan: an inline table, or a TOML file declaring `path` and `sha256`; declaring both is rejected. Loading validates the [evaluation plan schema](#evaluation-plan) |
| `inputs.<role>` | Other named inputs such as testbenches, models, and stimulus files; declare `path` and `sha256`, with optional `format` (default `text`; simulation files may use `spice`) |
| `evaluator_inputs.<role>` | Trusted evaluator files using `path`, optional `format`/`source`, and either a fixed `sha256` or a nonempty `derived_from` list of authoritative solver-input roles. Roles and paths must be distinct from solver inputs. Jobs reference them as `input:<role>`; they are never materialized in the solver directory |
| `output` | Workspace-relative `path`, `format = "gds"`, `top_cell`, and positive-integer `max_bytes` |
| `provenance` | Optional preparation-source record with `path` and `sha256`; readable by maintainers but not materialized for the Agent |

A schematic task delivers the transistor-level schematic, declared PDK, and
testbench. Its comparison netlist is required as `evaluator_inputs.netlist`.
Simulation-specific DUT views also use evaluator roles. The solver can export
its own working netlist from the schematic using the declared EDA tools.
An ngspice task can declare `inputs.testbench_setup` to stage the fixture,
models and example analysis parameters with `/protocol/pre_layout.py`. The
solver supplies a local netlist to the helper. The JSON object maps fixture
names to setups. Each setup identifies the local DUT filename stem in
`circuit` and maps local file stems to solver input roles in `files`.
Use the `deck` stem for the ngspice testbench and `startup` for an optional
`.spiceinit`. Supply numeric `values` for `parameters.spice`, a `support`
profile for model paths and optional `libraries` relative to `PDK_PATH`.

<a id="task-coefficient"></a>

`coefficient` is an integer from 1 to 10 used in cross-task aggregation. It is
separate from the individual task's metric weights. Dataset authors own the
capability rubric and each assigned value; result consumers preserve the
recorded coefficient. See [aggregation](running.md#comparisons).
The default is 1 when `task.coefficient` is omitted.

The outer case accepts these fields; unknown fields are rejected:

| Case field | Meaning |
|---|---|
| `kind`, `id`, `title`, `status` | Required. `status` is `candidate`, `qualified`, `source-only` or `supporting-source`; only `candidate` and `qualified` cases with a `[task]` load as executable tasks |
| `[origin]` | Required `url` for source attribution |
| `[task]` | The executable task fields above |
| `distribution` | `public` (default) or `private`; see [asset rights](#asset-rights) |
| `in_core`, `core_order` | Boolean core membership and optional positive order; see [task files](#task-design) |
| `[presentation]` | Nonempty `category` and `summary` strings for browsing |
| `[toolchain]` | Backend settings and operation bindings; see [tool bindings](#tool-bindings-and-drc-waivers) |
| `[qualification]` | Optional `reference`: case-relative path of the author's reference GDS; see [qualification](#qualification) |
| `[[assets]]` | Author asset records, each with `path`, `role`, `visibility` (`agent`, `evaluator` or `maintainer`), `format` and lowercase `sha256`. Qualification checks the reference against the entry with the same `path`; evaluation reads no other asset record, and `visibility` grants no solver access |
| `[screening]` | Author metadata with `decision` (`include`, `defer` or `exclude`) and a nonempty `reason`; not used by evaluation |
| `role` | Author metadata; not used by evaluation |

`status = "candidate"` or `"qualified"` is declared metadata, not proof produced
by loading a file. The qualification commands verify actual witness evidence.
A missing witness cannot pass witness qualification; normal solver sessions
never receive a reference layout.

#### Input paths and snapshots

Each input declares a delivered `path` and SHA-256 digest. By default, the same
path locates the source relative to the case directory. `source` selects a
different case-relative file. All inputs remain inside their case; collection
notices are publication metadata and do not require a solver input. For example:

```toml
[task.inputs.stimulus]
path = "stimulus.spice"
source = "materials/stimulus.spice"
sha256 = "<SHA-256 of the stimulus file>"
format = "spice"
```

License files normally remain distribution metadata rather than solver inputs.
The source mapping applies to files that the task actually requires.
Paths must be normalized relative paths. Traversal, symlinks, directory inputs,
overlapping inputs, unknown fields and digest mismatches
are rejected.

The loader verifies and snapshots input bytes. `Task.materialize()` copies only
the files declared under `inputs`; it does not create a complete redistribution package. Inputs
appear at `/task/<path>` and output at `/workspace/<output.path>`. Case files are read directly from the selected Dataset snapshot, retaining their
original digest. HF snapshot links into the Hub blob cache are supported; other
asset symlinks remain rejected. An input change requires a matching digest in the affected case. Runtime isolation additionally requires read-only mounts and access controls.

`evaluator_inputs` remain outside the solver mount. For example, an author may
derive an LVS source with a native netlister and declare
`evaluator_inputs.lvs_source` with `derived_from = ["netlist"]`; the solver still
receives one complete circuit netlist. Derived files have no declared content
digest: task identity and qualification bind their authoritative origins,
while execution evidence snapshots and hashes the actual generated bytes.
An export timestamp therefore changes run evidence without changing the task
definition or invalidating qualification. Authors must validate that generated
representations preserve the declared circuit; a digest does not prove that
equivalence. Fixed evaluator inputs retain checksum verification.
The protocol publishes origin/format declarations for derived inputs and
identities for fixed inputs, without evaluator file paths or contents.

Source attribution is stored in the outer case table:

```toml
[origin]
url = "https://github.com/owner/repository/tree/revision/path/to/circuit"
```

This URL does not require an upstream checkout at runtime. Inputs and reference
assets have their own digests; PDK resources are pinned in `pdk.toml`.

#### Geometry constraints

Declare exactly one of `[task.constraints]` or `inputs.constraints`. Inline
constraints contain `hard` and `quality` arrays. They are
published through `/protocol/task.json` and passed to the evaluator as a JSON
snapshot named `input:constraints`; no extra solver file is created. Task loading
checks JSON compatibility, while the geometry backend validates supported rules.

An area objective can select its functional layers directly in `quality`, without
a hard outline limit. An empty `hard` list is valid when geometry measurements
are declared. Explicit implementation envelopes remain hard constraints.

Constraints specify object selection, relationships, units, tolerances and
measurement methods. Electrical correspondence and trusted geometry analysis
identify the objects. Allowed device swaps, fingering, merging and equivalent
geometry must be explicit. The task also specifies functional-area layers and
exclusions. See the [geometry backend](tools.md#geometry) for supported checks.

<a id="evaluation-plan"></a>

#### Evaluation plan

Declare `[task.evaluation]` or a digest-bound TOML file at `inputs.evaluation`,
but not both. Inline and file plans use the same schema. The runtime protocol
keeps the complete plan in the trusted framework, and the evaluation report retains its snapshot,
format and digest. Inline plans are serialized as JSON; file plans retain their
original TOML bytes.

Neither representation is a solver input: even a file declared at
`inputs.evaluation` is excluded from the solver mount and manifest. The problem
document must state all solve requirements and explicitly reference any required
netlists, stimuli, constraints or resource information. It must not depend on
access to internal jobs, calibration observations or backend identities.

An evaluation plan contains `mode`, `jobs`, `metrics`, optional `scoring` and
frozen `pre_layout` calibration when metrics use source baselines.
Core cases (`in_core = true`) must be `qualified` and declare a scored
`post_layout` plan.

| Object | Fields and semantics |
|---|---|
| `mode` | `physical` performs physical validation only; `characterization` is for independent circuit measurement; only `post_layout` can establish complete task success |
| `pre_layout` | Frozen source `jobs` keyed by ID, `source_report_sha256`, and `backends` identities. Each source stores operation, inputs, outputs, parameters, input digests and measurements; these jobs are not executed during candidate evaluation |
| `jobs[]` | Unique `id`, `stage` (`check` / `extract` / `simulate` / `measure`), logical `operation`, and named `inputs`; optional `outputs`, `requires`, `gate`, and `parameters` |
| `inputs` | Names mapped to data references: `candidate` is the frozen GDS, `task` is a JSON description generated from the loaded configuration, `input:<role>` is a declared task file, and `job:<id>:<output>` is an upstream artifact |
| `outputs`, `requires` | Output-name to format mappings; artifact references create dependencies automatically, while `requires` adds prerequisites that produce check evidence only |
| `gate` | A check step may be marked `artifact`, `drc`, `lvs`, or `constraint`. A layout plan has one of each of the first three, and each must check the candidate GDS directly |
| `parameters` | A parameter table interpreted by the backend, such as measurement names and units, load, temperature, seed, or output filename. The core only checks that it can freeze the table as JSON; it does not interpret EDA syntax |
| `metrics[]` | Unique `id`, `category` (`physical` / `performance`), `observations` (`<job>:<measurement>`), `unit`, `direction` (`minimize` / `maximize` / `target`), and `aggregation` (`min` / `max`); optional `requirement = { lower/upper, rationale }` for justified functional bounds |
| `metrics[].dimension` | For every source-paired metric: `response`, `bias` or `supply` |
| `metrics[].baseline`, `normalization`, `scale` | Same-condition source observations paired with `observations`, normalization rule and optional scale as defined under [electrical quality](#electrical-quality) |
| `metrics[].quality_target` | Optional finite `value` and engineering `rationale` for quality 1; retains source pairing and does not impose an acceptance bound |
| `scoring` | `method = "layout"`, `area_metric`, positive fixed `area_target`, complete `weights` table and nonempty `rationale`; see [metric weights](#metric-weights) |

A post-layout plan has artifact, DRC and LVS gates on the candidate GDS. Extraction
depends on all three. Performance simulation must consume the extracted circuit,
and the plan must contain at least one performance metric. Physical
metrics may come from a successful check; performance metrics come from simulation
or post-simulation measurement. Dependency validation checks artifact flow;
backend validation establishes extraction and measurement correctness.

Use separate jobs for operating conditions. Every observation must satisfy its
bounds; `aggregation` affects only the displayed summary. A metric without bounds
has no acceptance threshold, though it may contribute source-paired quality.
An unscored `target` metric requires both bounds; a scored target uses its paired
source value and scale. Units must match exactly. Missing, nonfinite and wrong-unit
measurements are errors unless a trusted adapter explicitly establishes a
completed candidate response rejection. No implicit unit conversion is performed.

Backends receive only the inputs declared for their jobs. The `task` input
provides fields such as `output.top_cell` and `netlist_subcircuit`, without reference
layouts or preparation sources. Inline plans and constraints are available through
`input:evaluation` and `input:constraints`.

#### Tool bindings and DRC waivers

A case may include `[toolchain]` with backend
`type`/`settings` under `[toolchain.backends.<id>]` and operation bindings under
`[toolchain.bindings]`. These are host settings, separate from participant inputs.
Task loading validates inputs without starting tools. `load_toolchain_spec` in
`benchmarking.eda.toolchain` reads tool declarations and validates
bindings without importing EDA implementations. `load_toolchain` imports and
constructs only the selected adapters after validation. Python callers may supply
their own trusted factory registry. See [EDA backends](tools.md#eda-backend-contract).

The KLayout DRC adapter accepts case-local `parameters.waivers`. Each entry names
a report `category`, exact `cell`, a nonempty list of exact `markers` and a
nonempty `reason`. Only those markers are waived; unmatched violations fail.
Waivers apply to reviewed intentional structures and are recorded in the case
plan. The shared PDK deck and archived native report remain unchanged.

<a id="input-isolation"></a>

### Input isolation

Load only the declared task inputs and reviewed resource profiles into a solver
session. Keep witnesses, development probes, other cases, model/website/session credentials
and retained run evidence outside that environment. Check provenance and asset
rights before admitting new inputs. Commercial sessions may receive explicitly reviewed tool license access under the
[external runtime contract](tools.md#external-commercial-runtimes); this does not
authorize other credentials or redistribution of license contents.

## Qualification

The qualification command evaluates an explicitly supplied reference GDS once
with the complete physical and electrical plan. It does not call a model or use a
participant session. Apply the [validity and quality principle](#validity-and-quality)
when defining that plan: qualification proves feasibility, while the score records
solution quality. A low finite reference score is not a qualification failure.
Qualification follows the default [EDA time-limit policy](tools.md#eda-backend-contract):
started jobs may finish without a per-job deadline.

Declare the reference in the author's `case.toml`. When an `[[assets]]` entry has
the same `path`, the reference bytes must match its `sha256`:

```toml
[qualification]
reference = "reference/CASE.gds"

[[assets]]
path = "reference/CASE.gds"
role = "reference"
visibility = "maintainer"
format = "gds"
sha256 = "<SHA-256 of the reference GDS>"
```

Run it to establish feasibility for a selected reference and evaluation plan:

```bash
python -m benchmarking.evaluation qualify audit \
  --dataset /path/to/dataset --case CASE_ID
python -m benchmarking.evaluation qualify run \
  --dataset /path/to/dataset --case CASE_ID \
  --output /path/to/new-qualification
python -m benchmarking.evaluation qualify verify \
  --dataset /path/to/dataset --case CASE_ID \
  --output /path/to/new-qualification
```

`audit` takes no `--output`. `run` creates a new `--output` directory and accepts
`--image` to override the tool image; `verify` reads an existing one.
`--revision` selects an HF Dataset revision; for an HF Dataset, `qualify` also
downloads the snapshot's `reference/` files.

A passing run leaves one compact, portable `qualification.json`. Waveforms, logs and other
run files are scratch by default. Add `--retain-evaluation` to `run` to keep them
in `output/evaluation`, including failed runs. Failed runs do not write a passing
`qualification.json`; retry with a fresh output directory. `verify` checks the recorded
passing outcome, reference bytes, and the authoritative and fixed evaluator inputs
referenced by the plan.
For derived evaluator files it checks the declared origins; generated bytes remain
hashed in the original run evidence and do not impose timestamp freshness.
It does not compare the current task contract,
evaluation plan, PDK declaration, backend identities or evaluator code with the
recorded run. A passing verification therefore confirms historical reference
evidence for matching bytes; evidence that a changed plan or environment passes
requires a new run. Qualification does not certify participant harness behavior.
Use a separate author verification snapshot containing the reference; ordinary
participant Datasets need no reference or qualification report.

Dataset loading and ordinary evaluation do not consume retained qualification
reports. A `qualified` status alone does not establish acceptance. A full
qualification requires a passing complete plan on the same reference GDS; it
establishes feasibility under declared conditions, not manufacturing signoff or
participant performance. Separate repeated runs may be used when numerical
stability itself needs study.

`audit` performs contract classification without an EDA run. `run` repeats this
preflight automatically. Explicit
requirements need a functional rationale; performance targets belong in quality
normalization and weights. The retained report includes this classification.
The audit cannot establish that a written rationale is physically justified;
authors must review it and the invalid/valid-degraded controls. On failure,
diagnose the contract, measurement and environment before changing the reference.

### Changed inputs and interpretation

A passing report binds historical reference evidence to its recorded conditions.
Changing executable requirements, authoritative inputs, the evaluation plan or
affected tools requires validation of that changed scope. `verify` alone does not
establish that the changed plan or environment passes. Prose requirements are
semantic inputs; editorial changes preserving requirements do not require a new
electrical run. Loading a Dataset does not consume author qualification reports.
