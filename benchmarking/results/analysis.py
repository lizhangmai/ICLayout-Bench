"""Analysis of service results; no evaluator or private-package dependency."""

import csv
import json
from pathlib import Path

from benchmarking.files import Asset, atomic_write
from benchmarking.protocol import evaluation_mode, layout_score_value
from benchmarking.results.statistics import model_usage_summary, score_summary


def _csv(path, columns, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows({key: row.get(key) for key in columns} for row in rows)
    Path(path).chmod(0o600)


def export_session_result(result, destination):
    """Export service-reported data, preserving its evaluation mode and missing values.

    This is not local cryptographic verification of the private judge's evidence.
    The complete response and its digest accompany analysis tables.
    """
    from benchmarking.protocol import PROTOCOL, json_bytes

    if result.get("protocol") != PROTOCOL or result.get("state") not in {
        "complete",
        "error",
    }:
        raise ValueError("Expected a terminal layout-http result")
    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False)
    raw = json_bytes(result)
    atomic_write(output / "result.json", raw)
    receipt = result.get("submission") or {}
    row = {
        key: result.get(key)
        for key in (
            "session_id",
            "task_id",
            "task_sha256",
            "outcome",
            "task_success",
            "failure_reason",
        )
    }
    row.update(
        evaluation_mode=evaluation_mode(result),
        candidate_sha256=receipt.get("candidate_sha256"),
        score=layout_score_value(result.get("score")),
        **result["condition"],
        **result["usage"],
    )
    for key in ("tool_identity", "limits", "provenance"):
        row[key] = json.dumps(result[key], sort_keys=True)
    _csv(output / "summary.csv", tuple(row), [row])
    metrics = []
    for name, metric in result.get("metrics", {}).items():
        metrics.append(
            {
                "session_id": result["session_id"],
                "metric": name,
                "value": metric.get("value"),
                "unit": metric.get("unit"),
                "status": metric.get("status"),
            }
        )
    _csv(
        output / "metrics.csv",
        ("session_id", "metric", "value", "unit", "status"),
        metrics,
    )
    atomic_write(
        output / "manifest.json",
        json_bytes(
            {
                "source_sha256": Asset(raw, "json").sha256,
                "verification": "service_reported",
                "missing_csv_values": "empty",
                "files": {
                    name: Asset((output / name).read_bytes(), "binary").identity()
                    for name in ("result.json", "summary.csv", "metrics.csv")
                },
            }
        ),
    )
    return output


def export_results(results, destination):
    """Compare like conditions; incomplete/error results never become zero scores.

    This consumes disclosed service results, not private evaluator artifacts.
    Evaluation modes are retained, not changed by analysis.
    """
    from collections import defaultdict

    from benchmarking.protocol import PROTOCOL, json_bytes

    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    groups = defaultdict(list)
    rows = []
    seen = set()
    for result in results:
        if result.get("protocol") != PROTOCOL or result.get("test_only"):
            raise ValueError(
                "Only real protocol results can enter measurement analysis"
            )
        sid = result["session_id"]
        if sid in seen:
            raise ValueError("Duplicate session")
        seen.add(sid)
        binding = {
            key: result[key]
            for key in ("condition", "tool_identity", "limits")
        }
        binding["evaluation_mode"] = evaluation_mode(result)
        cohort = Asset(json_bytes(binding), "json").sha256
        value = layout_score_value(result.get("score"))
        if result.get("outcome") == "error" or result.get("state") not in {
            "complete",
            "error",
        }:
            value = None
        row = {
            "cohort": cohort,
            "session_id": sid,
            "task_id": result["task_id"],
            "task_sha256": result["task_sha256"],
            "state": result["state"],
            "outcome": result.get("outcome"),
            "score": value,
            "evaluation_mode": evaluation_mode(result),
            **result["condition"],
            **result["usage"],
        }
        rows.append(row)
        groups[(cohort, result["task_id"], result["task_sha256"])].append(row)
    atomic_write(output / "results.json", json_bytes(results))
    if rows:
        _csv(output / "runs.csv", tuple(rows[0]), rows)
    summaries = []
    for (cohort, task, sha), group in sorted(groups.items()):
        statistics = score_summary(row["score"] for row in group)
        summaries.append(
            {
                "cohort": cohort,
                "task_id": task,
                "task_sha256": sha,
                "trials": len(group),
                "measured": statistics.measured,
                "unknown": len(group) - statistics.measured,
                "mean": statistics.mean,
                "sample_stddev": statistics.sample_stddev,
                "pass": sum(row["outcome"] == "pass" for row in group),
                "fail": sum(row["outcome"] == "fail" for row in group),
                "no_submission": sum(
                    row["outcome"] == "no_submission" for row in group
                ),
                "infrastructure_error": sum(row["outcome"] == "error" for row in group),
            }
        )
    if summaries:
        _csv(output / "tasks.csv", tuple(summaries[0]), summaries)
    atomic_write(
        output / "manifest.json",
        json_bytes(
            {
                "verification": "service_reported",
                "missing_csv_values": "empty",
                "files": {
                    p.name: Asset(p.read_bytes(), "binary").identity()
                    for p in sorted(output.iterdir())
                    if p.is_file()
                },
            }
        ),
    )
    return output


def export_participant_results(results, destination):
    """Export task cost, duration and native usage separately from judge verdicts."""
    from benchmarking.results.normalization import normalize

    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    rows, groups = [], {}
    for result in results:
        evaluation, condition, task, _, repetition = normalize(result)
        usage = result.get("model_usage") or {}
        row = {"task": task, "session_id": evaluation["session_id"], "repetition": repetition,
               "harness": condition["harness"], "model": condition["model"],
               "effort": condition["effort_resolved"], "outcome": evaluation["outcome"],
               **(usage.get("tokens") or {}), "api_seconds": usage.get("api_seconds"),
               "cost_per_task": usage.get("cost"), "currency": usage.get("currency"),
               "cost_source": usage.get("cost_source"),
               "usage_aggregation": usage.get("aggregation"),
               "output_tokens_missing_records": (usage.get("coverage") or {}).get("output_tokens", {}).get("missing"),
               "cost_missing_records": (usage.get("coverage") or {}).get("cost", {}).get("missing"),
               "missing_attempts": usage.get("missing_attempts"),
               "wall_seconds": (result.get("execution") or {}).get("elapsed_seconds")}
        rows.append(row)
        key = (condition["harness"], condition["model"], condition["effort_resolved"])
        groups.setdefault(key, []).append(result.get("model_usage"))
    from benchmarking.results.usage import TOKEN_FIELDS
    columns = ("task", "session_id", "repetition", "harness", "model", "effort", "outcome",
               *TOKEN_FIELDS, "api_seconds", "cost_per_task", "currency",
               "cost_source", "wall_seconds")
    columns += ("usage_aggregation", "output_tokens_missing_records", "cost_missing_records", "missing_attempts")
    _csv(output / "runs.csv", columns, rows)
    summaries = [{"harness": key[0], "model": key[1], "effort": key[2], **model_usage_summary(values)}
                 for key, values in groups.items()]
    atomic_write(output / "summary.json", (json.dumps(summaries, indent=2) + "\n").encode())
    atomic_write(output / "results.json", (json.dumps(results, indent=2) + "\n").encode())
    manifest = {"usage_provenance": "participant_reported", "missing_csv_values": "empty",
                "files": {p.name: Asset(p.read_bytes(), "binary").identity()
                          for p in sorted(output.iterdir()) if p.is_file()}}
    atomic_write(output / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    return output


def _comparison_record(raw):
    """Check consistency of disclosed fields without claiming evidence verification."""
    from benchmarking.protocol import PARTICIPANT_RESULT_FORMAT
    from benchmarking.results.normalization import normalize

    if not isinstance(raw, dict) or raw.get("format") != PARTICIPANT_RESULT_FORMAT:
        raise ValueError("Expected a participant result")
    if not isinstance(raw.get("evaluation"), dict):
        raise TypeError("Expected an evaluation object")
    evaluation, condition, task, identity, repetition = normalize(raw)
    summary = raw.get("summary", {})
    for name in ("execution", "model_usage"):
        if raw.get(name) is not None and not isinstance(raw[name], dict):
            raise TypeError(f"Expected a structured {name}")
    for obj, field in ((summary, "failure"), (summary, "evaluation_result"),
                       (raw.get("execution") or {}, "failure"),
                       (identity, "benchmark"), (evaluation, "submission"), (evaluation, "diagnostics")):
        if obj.get(field) is not None and not isinstance(obj[field], dict):
            raise TypeError(f"Expected a structured {field}")
    service = summary.get("evaluation_result", summary)
    outcome = evaluation["outcome"]
    termination = evaluation.get("termination")
    score = layout_score_value(evaluation.get("score"))
    for key, expected in (("session_id", evaluation["session_id"]), ("task", task),
                          ("model", condition["model"]), ("harness", condition["harness"]),
                          ("evaluation_mode", evaluation_mode(evaluation))):
        if key in summary and summary[key] != expected:
            raise ValueError(f"Conflicting summary {key}")
    for key, expected in (("score", score), ("outcome", outcome), ("task_success", evaluation.get("task_success"))):
        if key in service and service[key] != expected:
            raise ValueError(f"Conflicting service {key}")
    if "evaluation_result" in summary and (summary.get("outcome") != "error" or summary.get("score") is not None):
        raise ValueError("Invalid runner error override")
    if termination == "infrastructure_error" and score is not None:
        raise ValueError("Infrastructure interruption cannot carry a score")
    if (score is not None and score > 0
            and (outcome != "pass" or termination in {"budget_exhausted", "agent_error"})):
        raise ValueError("Positive score conflicts with outcome or termination")
    plans = raw.get("identity", {}).get("plan", [])
    if plans:
        plan, = plans
        binding = raw["identity"].get("inputs", {}).get(task, {})
        measured = evaluation.get("condition") or {}
        if (plan["tasks"] != [task] or repetition > plan["repetitions"]
                or ("inputs" in raw["identity"] and task not in raw["identity"]["inputs"])
                or ("case_sha256" in binding and binding["case_sha256"] != evaluation.get("task_sha256"))
                or ("model" in measured and measured["model"] != condition["model"])
                or any(key in summary and summary[key] != value
                       for key, value in plan.get("resolved", {}).items()
                       if key in {"effort_requested", "effort_resolved", "provider_effective_effort"})):
            raise ValueError("Evaluation conflicts with the recorded plan")
    return evaluation, condition, task, identity, repetition, score


def _declared_column(plan):
    # Skill manifests retain a scheme digest only. Do not reconstruct tool declarations.
    return {"harness": plan["harness"], "model": plan["model"],
            "effort_resolved": plan["resolved"].get("effort_resolved", plan["effort"]),
            "scheme_sha256": plan["scheme_sha256"]}


def _column_key(column):
    from benchmarking.execution.harness import scheme_identity
    from benchmarking.protocol import digest

    return (column["harness"], column["model"], column["effort_resolved"],
            column.get("scheme_sha256", digest(scheme_identity({}))))


# Runner and provider failures can accompany an independent no-submission verdict.
# Keep their service records intact and exclude them only from derived comparisons.
_UNDECIDED = {
    "authentication", "quota_exhausted", "rate_limit", "network_transient", "provider_overloaded",
    "harness_configuration", "service_failure", "evaluation_tool_error", "storage_unavailable",
    "license_unavailable", "runner_interrupted", "operator_interrupted", "unknown",
}


def export_comparison(results, destination, *, sources=(), incomplete=()):
    """Compare explicit participant exports with the archive's context and condition rules."""
    from collections import Counter

    from benchmarking.files import write_json
    from benchmarking.protocol import digest
    from benchmarking.results.comparison import aggregate
    from benchmarking.results.statistics import resource_distribution

    rows, runs, sessions = [], [], set()
    for path, content in results:
        try:
            raw = json.loads(content)
            evaluation, condition, task, identity, repetition, score = _comparison_record(raw)
        except (AttributeError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid participant record {path}: {exc}") from exc
        session = evaluation["session_id"]
        if not isinstance(session, str) or not session or session in sessions:
            raise ValueError(f"Missing or duplicate session ID: {path}")
        sessions.add(session)
        outcome = evaluation["outcome"]
        summary = raw.get("summary") or {}
        termination = evaluation.get("termination")
        execution = raw.get("execution") or {}
        failure = (summary.get("failure") or {}).get("category")
        launch_failure = (execution.get("failure") or {}).get("category")
        # Keep the service score visible even when the runner disqualifies a launch.
        error = (outcome == "error" or summary.get("outcome") == "error"
                 or termination == "infrastructure_error" or evaluation["state"] == "error"
                 or failure in _UNDECIDED or launch_failure in _UNDECIDED
                 or evaluation.get("failure_category") in _UNDECIDED)
        resources = condition.pop("solver_resources", None)
        cid = digest(condition)
        mode = evaluation_mode(evaluation)
        reported = None if error else score
        rows.append({
            "id": session, "task_id": task, "title": None, "task_version": digest([task, identity]),
            "condition_id": cid, "condition": condition, "method": "layout",
            "solver_resources": resources, "score": reported, "outcome": "error" if error else outcome,
            "evaluation_mode": mode, "evaluation": evaluation, "data": raw,
        })
        runs.append({
            "session_id": session, "condition_id": cid, "task": task, "repetition": repetition,
            "harness": condition["harness"], "model": condition["model"],
            "effort": condition["effort_resolved"], "evaluation_mode": mode,
            "outcome": outcome, "termination": termination, "service_score": score,
            "score": reported, "error": error, "failure": failure, "execution_failure": launch_failure,
            "runner_outcome": summary.get("outcome"), "harness_error": summary.get("harness_error"),
            "task_success": evaluation.get("task_success"),
            "evaluation_failure": evaluation.get("failure_category"),
            "wall_seconds": execution.get("elapsed_seconds"),
            "benchmark_version": (identity.get("benchmark") or {}).get("version"),
            "benchmark_commit": (identity.get("benchmark") or {}).get("commit"),
            "task_sha256": identity.get("task_sha256"),
            "candidate_sha256": (evaluation.get("submission") or {}).get("candidate_sha256"),
            "process_checks": (evaluation.get("diagnostics") or {}).get("completed"),
            "model_requests": (raw.get("model_usage") or {}).get("request_count"),
            "path": str(path), "sha256": digest(content),
        })
    try:
        report = aggregate(rows, [source["selection"] for source in sources], {},
                           project_plan=_declared_column, match_key=_column_key)
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid comparison metadata or usage: {exc}") from exc
    if incomplete:
        # There may be an entire missing condition. No common sample is established.
        for total in report["totals"]:
            total.update(common_tasks=None, mean=None)
    indexed = {run["session_id"]: run for run in runs}
    cells = []
    for cell in report["cells"]:
        group = [indexed[sid] for sid in cell["run_ids"]]
        timing = resource_distribution(r["wall_seconds"] for r in group)
        decided = [r for r in group if not r["error"]]
        passed = sum(r["outcome"] == "pass" for r in decided)
        cell.update(wall_seconds=timing, decided=len(decided),
                    service_outcomes=dict(Counter(r["outcome"] for r in group)),
                    terminations=dict(Counter(r["termination"] for r in group if r["termination"])),
                    failures=dict(Counter(r["failure"] for r in group if r["failure"])),
                    evaluation_failures=dict(Counter(r["evaluation_failure"] for r in group
                                                     if r["evaluation_failure"])),
                    candidate_pass_rate=passed / len(decided) if decided else None)
        cells.append({**cell, "task": group[0]["task"], **cell["outcomes"],
                      "mean_wall_seconds_known": timing["mean_known"], "timed": timing["known"]})
    summary = {"output": str(destination), "terminal": len(runs), "incomplete": len(incomplete),
               "errors": sum(run["error"] for run in runs), "conditions": len(report["conditions"])}
    output = Path(destination)
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    _csv(output / "runs.csv", ("session_id", "condition_id", "task", "repetition", "harness", "model",
                               "effort", "evaluation_mode", "outcome", "termination", "service_score",
                               "score", "error", "failure", "runner_outcome", "harness_error", "task_success",
                               "execution_failure", "evaluation_failure", "wall_seconds", "benchmark_version",
                               "benchmark_commit", "task_sha256", "candidate_sha256", "process_checks",
                               "model_requests", "path", "sha256"), runs)
    _csv(output / "cells.csv", ("task", "task_key", "condition_id", "count", "measured", "mean",
                                "stddev", "pass", "fail", "no_submission", "error", "decided", "candidate_pass_rate",
                                "timed", "mean_wall_seconds_known"), cells)
    write_json(output / "comparison.json", {"format": "iclayout-comparison-v1",
               "verification": "participant_reported", "sources": sources, "summary": summary,
               "runs": runs, "incomplete": incomplete, **report})
    return summary
