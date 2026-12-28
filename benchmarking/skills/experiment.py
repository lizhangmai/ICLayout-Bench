"""Bind a fresh local condition to a skill inventory outside the runner identity."""

import json
import platform
from datetime import UTC, datetime
from pathlib import Path

from benchmarking.eda.images import tool_image
from benchmarking.execution.harness import scheme_identity
from benchmarking.files import read_file, relative, write_json
from benchmarking.participants.attempt.storage import case_identity
from benchmarking.participants.batch import runner
from benchmarking.participants.batch.coordinator import status
from benchmarking.participants.batch.plan import (
    ExperimentRequest,
    plan_conditions,
    prepare_batch,
)
from benchmarking.protocol import digest
from benchmarking.results.analysis import export_comparison
from benchmarking.skills.installation import fingerprints

FORMAT = "iclayout-experiment-v1"


def run(args, *, probes=None, boundaries=None):
    request = ExperimentRequest(
        config=[args.config], matrix=None, case=args.case, repetitions=None, concurrency=None,
        dataset=None, revision=None, offline=args.offline, image=tool_image(args.image),
        endpoint=None, token_env="ICLAYOUT_BENCH_TOKEN", output=args.output, results_data=None,
        resume=False, replace_unfinished=False,
    )
    config_hash = digest(args.config.read_bytes())
    plan = plan_conditions(request, probes=probes)
    if len(plan.conditions) != 1:
        raise ValueError("Choose one effort per output or use benchmarking.run for a matrix")
    condition = plan.conditions[0]
    row = condition.row
    if "dataset" not in row:
        raise ValueError("Include a [dataset] table in the local experiment TOML")
    source = Path(row["dataset"]["source"])
    if source.is_dir() and args.output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Choose --output outside the Dataset")
    if args.output.exists() or args.output.is_symlink():
        raise FileExistsError(f"Choose a fresh --output. For recovery use benchmarking.run --resume: {args.output}")
    selection = {k: row[k] for k in ("tasks", "harness", "model", "effort", "dataset",
                                      "repetitions", "concurrency")}
    selection["resolved"] = condition.selection.condition
    selection["scheme_sha256"] = digest(scheme_identity(row.get("scheme", {})))
    if args.dry_run:
        return {"dry_run": True, "selection": selection, "output": str(args.output)}, 0

    options, (slot,) = prepare_batch(request, plan, probes=probes)
    if digest(args.config.read_bytes()) != config_hash:
        raise ValueError("Configuration changed during planning. Retry with a stable TOML file.")
    manifest = {
        "format": FORMAT, "created_at": datetime.now(UTC).isoformat(),
        "benchmark": slot.identity["benchmark"], "skills": fingerprints(),
        "python": platform.python_version(), "platform": platform.platform(),
        "config_sha256": config_hash, "selection": selection,
        "runs": [
            {"task": task, "repetition": rep,
             "identity_sha256": digest(case_identity(slot.identity, task)),
             "directory": runner.slot_name(row, task, rep, options.case_paths)}
            for task in row["tasks"] for rep in range(1, row["repetitions"] + 1)
        ],
    }
    args.output.mkdir(parents=True, mode=0o700)
    write_json(slot.output / "experiment.json", manifest)
    code = runner.execute_condition(options, row, condition.selection, slot.output, slot.identity,
                                    set(), boundaries)
    progress = status(slot.output)
    finished = progress["states"].get("finished", 0)
    return {"experiment": str(slot.output / "experiment.json"), "states": progress["states"],
            "scheduled": len(manifest["runs"])}, code or int(finished != len(manifest["runs"]))


def report(inputs, output):
    """Read only the selected records, including every planned repetition."""
    sources, results, incomplete = [], [], []
    for path in inputs:
        path = path.absolute()
        if path.is_dir():
            path = path / "experiment.json"
        if path.name == "result.json":
            results.append((path, read_file(path.parent, path.name)))
            continue
        if path.name != "experiment.json":
            raise ValueError(f"Supply an experiment directory or participant result.json: {path}")
        content = read_file(path.parent, path.name)
        manifest = json.loads(content)
        if manifest["format"] != FORMAT:
            raise ValueError(f"Unknown experiment format: {path}")
        expected = [(task, rep) for task in manifest["selection"]["tasks"]
                    for rep in range(1, manifest["selection"]["repetitions"] + 1)]
        if not expected or [(item["task"], item["repetition"]) for item in manifest["runs"]] != expected:
            raise ValueError(f"Inconsistent experiment schedule: {path}")
        sources.append({"path": str(path), "sha256": digest(content), "skills": manifest["skills"],
                        "selection": manifest["selection"]})
        for run in manifest["runs"]:
            directory = relative(run["directory"], "run directory")
            file = path.parent / directory / "result.json"
            try:
                raw = read_file(path.parent, f"{directory}/result.json")
            except FileNotFoundError:
                incomplete.append({**run, "path": str(file), "state": "missing"})
                continue
            data = json.loads(raw)
            if digest(data["identity"]) != run["identity_sha256"]:
                raise ValueError(f"Experiment identity mismatch: {file}")
            summary = data.get("summary") or {}
            if data["state"] != "finished":
                incomplete.append({**run, "path": str(file), "state": data["state"],
                                   "harness_error": summary.get("harness_error"),
                                   "failure": (summary.get("failure") or {}).get("category")})
                continue
            if (summary.get("repetition") != run["repetition"]
                    or data["evaluation"]["task_id"] != run["task"]):
                raise ValueError(f"Unexpected task or repetition: {file}")
            results.append((file, raw))
    summary = export_comparison(results, output, sources=sources, incomplete=incomplete)
    return summary, int(bool(incomplete or summary["errors"]))
