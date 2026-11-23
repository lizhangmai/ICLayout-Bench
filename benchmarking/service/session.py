"""Record an explicitly supplied session and independently evaluate its accepted snapshot."""

import json
import shutil
import time
from dataclasses import replace
from pathlib import Path

from benchmarking.evaluation.feedback import (
    feedback_details,
    participant_files,
    publish_check_files,
)
from benchmarking.evaluation.runner import run_evaluation
from benchmarking.evaluation.scoring import attempt_score
from benchmarking.evidence.identity import (
    SESSION_SOURCE_FILES,
    evaluation_identity,
    package_source,
)
from benchmarking.evidence.journal import RecordingError, RunRecorder
from benchmarking.execution._scripts import benchmark_feedback as opinions
from benchmarking.execution.harness import PROCESS_FEEDBACK_CAPABILITY
from benchmarking.execution.inference import (
    INFERENCE_SOURCE_FILES,
    USAGE_FIELDS,
    validate_harness_wire,
)
from benchmarking.execution.tools.budget import tool_deadline
from benchmarking.execution.workspace.environment import task_message
from benchmarking.files import Asset, ReadOnlyMount, atomic_write
from benchmarking.protocol import CHECK_FILES_MOUNT

__all__ = ["run_session"]

CHECK_FILES_DIRECTORY = ".participant-checks"


def run_session(task, config, resources, backends, destination: Path, *, session, inference=None, execution=None, resume=False):
    if task.hours is not None:
        config = replace(config, wall_seconds=task.wall_seconds)
    if task.evaluation is None or task.evaluation.mode != "post_layout":
        raise ValueError("Agent runs require a post_layout task plan")
    operations = {job.operation for job in task.evaluation.jobs}
    if not operations <= backends.keys():
        raise ValueError("Missing evaluation backend bindings")
    if inference:
        validate_harness_wire(config.harness.wire_api, inference.config.wire_api)
    destination = destination.absolute()
    if not resume and (destination.exists() or destination.is_symlink()):
        raise FileExistsError(destination)
    execution = json.loads(json.dumps(execution, allow_nan=False))
    if resume:
        previous = json.loads((destination / 'run.json').read_bytes())
        if previous.get('phase') != 'running':
            raise ValueError('Cannot resume a terminal evaluator run')
        # Compare frozen identities before repairing or writing any old evidence.
        def archive(asset):
            return {**asset.identity(), 'path': f'artifacts/{asset.sha256}'}
    else:
        recorder = RunRecorder(destination)
        archive = recorder.archive
    message = task_message(task, config)
    task_assets = task.input_assets()
    fixture_helpers = ("execution/_scripts/pre_layout.py",) if "testbench_setup" in task_assets else ()
    report = {"events": {"path": "events.jsonl"}, "run_kind": "offline_cli_development", "task_sha256": task.digest,
              "task_witnessed": task.witnessed,
              "agent_id": config.id, "harness": config.harness.identity(),
              "configuration": archive(config.source), "execution": execution,
              "command": list(config.command), "public_environment": config.environment,
              "prompt": archive(Asset(message.encode(), "text")),
              "task": archive(task.evaluation_inputs()["task"]),
              "inputs": {role: archive(asset) for role, asset in task_assets.items()},
              "agent_files": {name: archive(a) for name, a in config.files.items()},
              "resources": {name: archive(a.provenance if isinstance(a, ReadOnlyMount) else a)
                            for name, a in resources.items()},
              "implementation": {name: archive(Asset(package_source(name).read_bytes(), "python"))
                                 for name in ("evaluation/feedback.py", *SESSION_SOURCE_FILES,
                                              "execution/_scripts/snapshot.py",
                                              "execution/_scripts/workspace.py",
                                              "execution/_scripts/submit.py",
                                              "execution/_scripts/process_check.py",
                                              "execution/_scripts/benchmark_feedback.py",
                                              *fixture_helpers,
                                              "execution/harness.py")},
              "usage": {field: None for field in USAGE_FIELDS},
              "phase": "running", "outcome": None, "task_success": None, "evaluation": None,
              "phase_budgets": config.phase_budgets.identity()}
    if (task.evaluation.scoring is not None
            and task.evaluation.scoring.method == "layout"):
        # Keep evaluator or infrastructure failures visibly pending for a
        # scored task. Unscored standalone runs do not claim an official score.
        report["score"] = None
    if resume:
        if any(previous.get(key) != report.get(key) for key in
                ('task_sha256', 'configuration', 'inputs', 'resources', 'implementation', 'execution')):
            raise ValueError('Cannot resume changed or terminal evaluator run')
        recorder = RunRecorder.resume(destination, discard_incomplete_tail=True)
        archive = recorder.archive
        report = previous
    def save():
        recorder.save(report)

    if inference:
        inference.recorder = recorder
        report.update(run_kind="model_protocol_test" if inference.is_test else "model_cli_development",
                      inference_profile=archive(inference.config.source), inference=inference.public)
        for filename in INFERENCE_SOURCE_FILES:
            name = "execution/inference/" + filename
            report["implementation"][name] = archive(Asset(package_source(name).read_bytes(), "python"))
    save()
    if not resume:
        recorder.event("run.started", task_sha256=task.digest, agent_id=config.id)
    feedback_enabled = PROCESS_FEEDBACK_CAPABILITY in config.harness.capabilities
    # Raw files of each process check, mounted read-only for the solver. The
    # trusted copies remain under feedback/; this tree is removed after the solve.
    check_files = destination / CHECK_FILES_DIRECTORY
    if feedback_enabled:
        check_files.mkdir(mode=0o755, exist_ok=True)
        check_files.chmod(0o755)
        # A resumed solve keeps reading the files of its earlier checks.
        for previous in sorted((destination / "feedback").glob("check-*/report.json")):
            publish_check_files(previous.parent, participant_files(json.loads(previous.read_bytes())),
                                check_files / previous.parent.name)

    def process_feedback(candidate, sequence):
        feedback_root = destination / "feedback" / f"check-{sequence}"
        feedback_root.parent.mkdir(parents=True, exist_ok=True)
        evaluated = run_evaluation(
            task.evaluation,
            {**task.evaluation_inputs(), "candidate": candidate},
            backends,
            feedback_root,
            task_sha256=task.digest,
            task_witnessed=task.witnessed,
        )
        raw = (feedback_root / "report.json").read_bytes()
        files = participant_files(evaluated)
        publish_check_files(feedback_root, files, check_files / f"check-{sequence}")
        mounted = f"{CHECK_FILES_MOUNT}/check-{sequence}"
        participant_report = {
            "report_id": f"check-{sequence}", "candidate_sha256": candidate.sha256,
            "evaluator_identity": evaluation_identity(task, backends),
            **{key: evaluated.get(key) for key in
               ("outcome", "physical_valid", "specs_pass", "task_success")},
            "details": feedback_details(evaluated, bounded=False, files=files, files_root=mounted),
        }
        atomic_write(feedback_root / "participant-report.json",
                     json.dumps(participant_report, ensure_ascii=False, allow_nan=False).encode())
        return {
            "report": evaluated,
            "evaluator_identity": evaluation_identity(task, backends),
            "details": feedback_details(evaluated, files=files, files_root=mounted),
            "report_id": f"check-{sequence}",
            "report_ref": archive(Asset(raw, "json")),
        }

    session_kwargs = {"inference": inference, "recorder": recorder}
    if feedback_enabled:
        session_kwargs.update(feedback=process_feedback, check_files=check_files)
    try:
        result = session.run(task, config, resources, message, **session_kwargs)
    finally:
        # The solver can no longer read the mount; trusted copies stay in feedback/.
        shutil.rmtree(check_files, ignore_errors=True)
    if inference:
        if inference.shutdown_incomplete:
            raise RecordingError("Inference worker did not stop; run evidence remains incomplete")
        report["inference"] = inference.summary()
        # An inference profile alone does not prove model usage.  A request
        # that was denied before forwarding must remain an offline probe, while
        # deterministic transports retain the protocol-test label once they
        # actually receive a request.
        report["run_kind"] = report["inference"]["run_kind"]
        report["usage"] = report["inference"]["usage"]
        if report["inference"]["infrastructure_error"]:
            result.termination, result.reason = "infrastructure_error", "Inference service failed; see request statuses"
        elif report["inference"]["limit_reached"] and result.termination != "infrastructure_error":
            result.termination, result.reason = "budget_exhausted", "Inference request budget exhausted"
    report.update(phase="stopped", termination=result.termination, reason=result.reason,
                  elapsed_seconds=result.elapsed_seconds, exit_code=result.exit_code,
                  budget_overrun_seconds=max(0.0, result.elapsed_seconds - config.wall_seconds),
                  submissions=result.submissions, console=archive(result.console),
                  console_truncated=result.console_truncated, environment=result.environment,
                  candidate=archive(result.candidate) if result.candidate is not None else None)
    if feedback_enabled:
        report["process_feedback"] = {"capability": PROCESS_FEEDBACK_CAPABILITY,
                                      "checks": result.process_feedback}
    if opinions.CAPABILITY in config.harness.capabilities:
        report["benchmark_feedback"] = {"capability": opinions.CAPABILITY,
                                        "reports": result.benchmark_feedback}
    save()  # Preserve submission/termination even if independent evaluation cannot finish.
    if result.candidate is not None:
        started = time.monotonic()
        try:
            evaluation_limit = config.phase_budgets.evaluation_seconds
            report.update(phase="evaluating", evaluation_started_epoch=time.time(),
                          evaluation_deadline_epoch=(time.time()+evaluation_limit
                                                     if evaluation_limit is not None else None))
            save()
            with tool_deadline(time.monotonic()+evaluation_limit if evaluation_limit is not None else None):
                evaluated = run_evaluation(task.evaluation,
                                       {**task.evaluation_inputs(), "candidate": result.candidate},
                                       backends, destination / "evaluation", task_sha256=task.digest,
                                       task_witnessed=task.witnessed)
            report.update(evaluation={"path": "evaluation/report.json",
                                     "sha256": Asset((destination/"evaluation/report.json").read_bytes(), "json").sha256},
                          outcome=evaluated["outcome"], task_success=evaluated["task_success"])
            if evaluated.get("score") is not None:
                report["score"] = evaluated["score"]
        except Exception as error:  # noqa: BLE001 -- retain the accepted snapshot on infrastructure failure
            report.update(outcome="error", task_success=None, evaluation_error=str(error))
        report["evaluation_seconds"] = time.monotonic() - started
    else:
        report.update(outcome="no_submission", task_success=False)
    if result.termination == "infrastructure_error":
        report.update(outcome="error", task_success=None)
        report["score"] = None
    if task.evaluation.scoring is not None:
        report["score"] = attempt_score(result.termination, report["outcome"], report.get("score"),
                                         method=task.evaluation.scoring.method)
    recorder.finish(report)
    return report
