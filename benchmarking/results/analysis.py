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


def export_comparison(results, destination, *, sources=(), incomplete=()):
    """Compare explicit participant exports with the archive's context and condition rules."""
    from collections import Counter

    from benchmarking.files import write_json
    from benchmarking.protocol import PARTICIPANT_RESULT_FORMAT, digest
    from benchmarking.results.comparison import aggregate
    from benchmarking.results.normalization import normalize
    from benchmarking.results.statistics import resource_distribution

    rows, runs, sessions = [], [], set()
    for path, content in results:
        raw = json.loads(content)
        if not isinstance(raw, dict) or raw.get("format") != PARTICIPANT_RESULT_FORMAT:
            raise ValueError(f"Expected a participant result: {path}")
        evaluation, condition, task, identity, repetition = normalize(raw)
        session = evaluation["session_id"]
        if not isinstance(session, str) or not session or session in sessions:
            raise ValueError(f"Missing or duplicate session ID: {path}")
        sessions.add(session)
        outcome = evaluation["outcome"]
        score = layout_score_value(evaluation.get("score"))
        summary = raw.get("summary") or {}
        termination = evaluation.get("termination")
        failure = (summary.get("failure") or {}).get("category")
        # Keep the service score visible even when the runner disqualifies a launch.
        error = (outcome == "error" or summary.get("outcome") == "error"
                 or termination == "infrastructure_error")
        cid = digest(condition)
        mode = evaluation_mode(evaluation)
        reported = None if error else score
        rows.append({
            "id": session, "task_id": task, "title": None, "task_version": digest([task, identity]),
            "condition_id": cid, "condition": condition, "method": "layout",
            "score": reported, "outcome": outcome,
            "evaluation_mode": mode, "evaluation": evaluation, "data": raw,
        })
        runs.append({
            "session_id": session, "condition_id": cid, "task": task, "repetition": repetition,
            "harness": condition["harness"], "model": condition["model"],
            "effort": condition["effort_resolved"], "evaluation_mode": mode,
            "outcome": outcome, "termination": termination, "service_score": score,
            "score": reported, "error": error, "failure": failure,
            "runner_outcome": summary.get("outcome"), "harness_error": summary.get("harness_error"),
            "task_success": evaluation.get("task_success"),
            "evaluation_failure": evaluation.get("failure_category"),
            "wall_seconds": (raw.get("execution") or {}).get("elapsed_seconds"),
            "path": str(path), "sha256": digest(content),
        })
    report = aggregate(rows, [], {})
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
                               "evaluation_failure", "wall_seconds", "path", "sha256"), runs)
    _csv(output / "cells.csv", ("task", "task_key", "condition_id", "count", "measured", "mean",
                                "stddev", "pass", "fail", "no_submission", "error", "decided", "candidate_pass_rate",
                                "timed", "mean_wall_seconds_known"), cells)
    write_json(output / "comparison.json", {"format": "iclayout-comparison-v1",
               "verification": "participant_reported", "sources": sources, "summary": summary,
               "runs": runs, "incomplete": incomplete, **report})
    return summary
