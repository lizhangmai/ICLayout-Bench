"""Bind a local condition to a skill inventory outside the runner identity."""

import json
import platform
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from benchmarking.eda.images import tool_image
from benchmarking.execution.harness import scheme_identity
from benchmarking.files import read_file, relative, write_json
from benchmarking.participants.attempt.storage import case_identity, case_lease_root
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
_UNFINISHED = {"pending", "running", "suspended", "finalizing", "blocked"}


def _selection(plan):
    fields = ("tasks", "harness", "model", "effort", "dataset", "repetitions", "resolved")
    return {**{k: plan[k] for k in fields},
            "scheme_sha256": digest(scheme_identity(plan.get("scheme", {})))}


@contextmanager
def _reading(path):
    try:
        yield
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ValueError(f"Invalid record {path}: {exc}") from exc


def _manifest(path):
    with _reading(path):
        return _read_schedule(path)


def _read_schedule(path):
    content = read_file(path.parent, path.name)
    data = json.loads(content)
    if data["format"] != FORMAT:
        raise ValueError(f"Unknown experiment format: {path}")
    selection = data["selection"]
    tasks, count = selection["tasks"], selection["repetitions"]
    if (not isinstance(tasks, list) or not tasks or len(set(tasks)) != len(tasks)
            or type(count) is not int or count < 1 or len(data["runs"]) != len(tasks) * count):
        raise ValueError(f"Invalid experiment schedule: {path}")
    paths = {}
    for index, item in enumerate(data["runs"]):
        task = tasks[index // count]
        rep = index % count + 1
        slot = relative(item["directory"], "run directory")
        directory = case_lease_root(slot, count)
        paths.setdefault(task, str(directory))
        if (item["task"] != task or item["repetition"] != rep
                or directory.parent != Path(runner.path_component(task))
                or slot != runner.slot_name(selection, task, rep, paths)):
            raise ValueError(f"Inconsistent experiment schedule: {path}")
        datetime.strptime(directory.name, "%Y%m%d-%H%M%S-%f")
    if "schedule_sha256" in data and data["schedule_sha256"] != digest([selection, data["runs"]]):
        raise ValueError(f"Changed experiment schedule: {path}")
    return data, paths, digest(content)


def _record(root, manifest, run):
    name = run["directory"] + "/result.json"
    with _reading(root / name):
        content = read_file(root, name)
        return _checked_result(root, manifest, run, content), content


def _checked_result(root, manifest, run, content):
    data = json.loads(content)
    identity = data["identity"]
    plan, = identity["plan"]
    declared = _selection(plan)
    expected = {**manifest["selection"], "tasks": [run["task"]]}
    if (digest(identity) != run["identity_sha256"] or manifest["benchmark"] != identity["benchmark"]
            or any(expected[k] != value for k, value in declared.items())
            or ("image" in manifest and manifest["image"] != identity["image"])):
        raise ValueError(f"Experiment identity mismatch: {root / run['directory']}")
    if data["state"] not in _UNFINISHED and data["state"] != "finished":
        raise ValueError("Unknown case state")
    if data["state"] == "finished" and (data["summary"]["repetition"] != run["repetition"]
                                        or data["evaluation"]["task_id"] != run["task"]):
        raise ValueError("Unexpected task or repetition")
    return data


def _unfinished(file, data, item):
    with _reading(file):
        if data["state"] not in _UNFINISHED:
            raise ValueError("Unknown case state")
        summary = data.get("summary") or {}
        plan, = data["identity"]["plan"]
        return {**item, "path": str(file), "state": data["state"],
                "harness": plan["harness"], "model": plan["model"],
                "session_id": summary.get("session_id"), "harness_error": summary.get("harness_error"),
                "failure": (summary.get("failure") or {}).get("category")}


def run(args, *, probes=None, boundaries=None):
    path = args.output / "experiment.json"
    config_hash = digest(args.config.read_bytes())
    cases, image, offline = args.case, args.image, args.offline
    paths = None
    if args.resume:
        manifest, paths, _ = _manifest(path)
        selected = manifest["selection"]
        if config_hash != manifest["config_sha256"] or cases:
            raise ValueError("Resume with the original TOML and omit --case to reuse the recorded tasks")
        cases = selected["tasks"]
        image = image or manifest.get("image")
        offline = offline or selected["dataset"]["local_files_only"]
        for item in manifest["runs"]:
            directory = args.output / item["directory"]
            if directory.resolve() != args.output.resolve() / item["directory"]:
                raise ValueError(f"Refusing to resume through a symlink: {directory}")
            _record(args.output, manifest, item)
    elif args.output.exists() or args.output.is_symlink():
        raise FileExistsError(f"Choose a fresh --output or use run --resume: {args.output}")

    request = ExperimentRequest(
        config=[args.config], matrix=None, case=cases, repetitions=None, concurrency=None,
        dataset=None, revision=None, offline=offline, image=tool_image(image),
        endpoint=None, token_env="ICLAYOUT_BENCH_TOKEN", output=args.output, results_data=None,
        resume=args.resume, replace_unfinished=False,
    )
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
    selection = {**_selection(condition.description()), "concurrency": row["concurrency"]}
    if args.resume and selection != selected:
        raise ValueError("Resolved condition differs from the original experiment")
    if args.dry_run:
        return {"dry_run": True, "selection": selection, "output": str(args.output)}, 0

    options, (slot,) = prepare_batch(request, plan, case_paths=paths, probes=probes)
    if digest(args.config.read_bytes()) != config_hash:
        raise ValueError("Configuration changed during planning. Retry with a stable TOML file.")
    runs = [
        {"task": task, "repetition": rep, "identity_sha256": digest(case_identity(slot.identity, task)),
         "directory": runner.slot_name(row, task, rep, options.case_paths)}
        for task in row["tasks"] for rep in range(1, row["repetitions"] + 1)
    ]
    if args.resume:
        if runs != manifest["runs"]:
            raise ValueError("Experiment identity changed. Restore the original inputs, image and runtime.")
    else:
        args.output.mkdir(parents=True, mode=0o700)
        write_json(path, {
            "format": FORMAT, "created_at": datetime.now(UTC).isoformat(),
            "benchmark": slot.identity["benchmark"], "image": slot.identity["image"],
            "skills": fingerprints(), "python": platform.python_version(), "platform": platform.platform(),
            "config_sha256": config_hash, "selection": selection, "runs": runs,
            "schedule_sha256": digest([selection, runs]),
        })
    code = runner.execute_condition(options, row, condition.selection, slot.output, slot.identity,
                                    set(), boundaries)
    scheduled = {item["directory"] for item in runs}
    states = Counter(item["state"] for item in status(slot.output)["cases"] if item["directory"] in scheduled)
    return {"experiment": str(slot.output / path.name), "states": dict(states),
            "scheduled": len(runs)}, code or int(states["finished"] != len(runs))


def report(inputs, output):
    """Read only the selected records, including every planned repetition."""
    sources, results, incomplete = [], [], []
    seen = set()
    for path in inputs:
        path = path.absolute()
        if path.is_dir():
            path = path / "experiment.json"
        if path.name == "result.json":
            with _reading(path):
                raw = read_file(path.parent, path.name)
                data = json.loads(raw)
                if data["state"] == "finished":
                    results.append((path, raw))
                    continue
                plan, = data["identity"]["plan"]
                task, = plan["tasks"]
                item = {"task": task, "repetition": (data.get("summary") or {}).get("repetition"),
                        "identity_sha256": digest(data["identity"])}
                sources.append({"path": str(path), "sha256": digest(raw), "selection": _selection(plan)})
                incomplete.append(_unfinished(path, data, item))
            continue
        if path.name != "experiment.json":
            raise ValueError(f"Supply an experiment directory or participant result.json: {path}")
        manifest, _, checksum = _manifest(path)
        sources.append({"path": str(path), "sha256": checksum, "skills": manifest["skills"],
                        "selection": manifest["selection"]})
        for run in manifest["runs"]:
            file = path.parent / run["directory"] / "result.json"
            try:
                data, raw = _record(path.parent, manifest, run)
            except FileNotFoundError:
                incomplete.append({**run, "path": str(file), "state": "missing"})
                continue
            if data["state"] != "finished":
                incomplete.append(_unfinished(file, data, run))
                continue
            results.append((file, raw))
    for entry in incomplete:
        path = Path(entry["path"]).resolve()
        if path in seen:
            raise ValueError(f"Duplicate unfinished case: {path}")
        seen.add(path)
    summary = export_comparison(results, output, sources=sources, incomplete=incomplete)
    return summary, int(bool(incomplete or summary["errors"]))
