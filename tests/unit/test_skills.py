"""Offline workflow tests. All circuits, agents and scores here are synthetic."""

import hashlib
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import tomli_w
import yaml
from helpers.participant import (
    ServiceFixture,
    attempt_boundaries,
    host_probes,
    in_process,
)

from benchmarking.skills.cli import main, parser
from benchmarking.skills.experiment import run
from benchmarking.skills.installation import ROOT

pytestmark = pytest.mark.unit


def test_portable_skill_resources():
    for name in ("iclayout-bench", "iclayout-eval"):
        directory = ROOT / name
        start, header, body = (directory / "SKILL.md").read_text().split("---", 2)
        metadata = yaml.safe_load(header)
        assert not start and set(metadata) == {"name", "description"}
        assert metadata["name"] == name
        assert re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", name) and len(name) <= 64
        assert 0 < len(metadata["description"]) <= 1024
        assert body.strip() and len(body.splitlines()) < 500
        links = re.findall(r"\]\(((?:references|assets)/[^)]+)\)", body)
        assert links
        for link in links:
            assert (directory / link).resolve().is_relative_to(directory)
            assert (directory / link).read_text().strip()


@pytest.mark.parametrize("harness", ["codex", "claude-code"])
def test_public_templates_dry_run_with_synthetic_index(harness, catalog, tmp_path, monkeypatch):
    source = ROOT / "iclayout-eval" / "assets" / f"{harness}.toml"
    template = tomllib.loads(source.read_text())
    assert template["harness"] == harness and template["tasks"]
    # Substitute only the public catalog bindings. Offline CI has no external Dataset.
    template["dataset"]["name"] = "all"
    template["tasks"] = ["synthetic-circuit"]
    config = tmp_path / "template.toml"
    config.write_text(tomli_w.dumps(template))
    monkeypatch.setenv("DATASET", str(catalog))
    output = tmp_path / "results"
    args = parser().parse_args(["run", "--config", str(config), "--output", str(output),
                                "--offline", "--dry-run"])
    data, code = run(args, probes=host_probes())
    assert code == 0 and data["selection"]["harness"] == harness
    assert data["selection"]["tasks"] == ["synthetic-circuit"] and not output.exists()


def test_discovery_links_preserve_unrelated_files(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    args = ["--agent", "all", "--json"]
    assert main(["check", *args]) == 1
    assert not list(tmp_path.iterdir())
    conflict = tmp_path / ".claude/skills/iclayout-eval"
    conflict.parent.mkdir(parents=True)
    conflict.write_text("personal skill")
    assert main(["install", *args]) == 2
    assert not (tmp_path / ".agents").exists()
    assert main(["uninstall", *args]) == 2
    assert conflict.read_text() == "personal skill"
    conflict.unlink()
    for action in ("install", "install", "check"):
        assert main([action, *args]) == 0
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert result["ok"] and len(result["data"]["links"]) == 4
    for item in result["data"]["links"]:
        assert (Path(item["path"]) / "SKILL.md").samefile(ROOT / item["skill"] / "SKILL.md")
    for action in ("uninstall", "uninstall"):
        assert main([action, *args]) == 0
    assert not conflict.is_symlink()
    project = tmp_path / "project"
    project.mkdir()
    assert main(["install", "--project", str(project), "--agent", "codex", "--role", "participant"]) == 0
    assert (project / ".agents/skills/iclayout-bench").is_symlink()
    assert not (project / ".agents/skills/iclayout-eval").exists()
    (project / ".claude").symlink_to(conflict.parent.parent)
    assert main(["install", "--agent", "claude", "--project", str(project)]) == 2
    assert not conflict.is_symlink()


def test_doctor_reports_missing_dependency_without_installing(monkeypatch, capsys):
    def probe(argv, **options):
        if argv[0] == "bwrap":
            raise FileNotFoundError("missing bwrap")
        return subprocess.CompletedProcess(argv, 0, stdout="ready")

    monkeypatch.setattr(subprocess, "run", probe)
    assert main(["doctor", "--image", "fixture", "--harness", "codex", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    failed, = [check for check in result["data"]["checks"] if not check["ok"]]
    assert failed["name"] == "bubblewrap" and "Bubblewrap" in failed["fix"]
    assert main(["doctor", "--timeout", "nan"]) == 2


@pytest.fixture
def catalog(executable_case, tmp_path):
    root = tmp_path / "public"
    process = root / "tasks/test"
    directory = process / "cells/cases/example"
    directory.mkdir(parents=True)
    pdk = process / "pdk.toml"
    pdk.write_text('id="fixture"\n')
    for item in ("problem.md", "checks.toml", "synthetic-source/circuit.spice"):
        (directory / item).parent.mkdir(exist_ok=True)
        shutil.copyfile(tmp_path / item, directory / item)
    config = tomllib.loads(executable_case.read_text())
    config["task"]["hours"] = 1
    config["in_core"] = False
    case = directory / "case.toml"
    case.write_text(tomli_w.dumps(config))
    row = {"id": config["id"], "in_core": False,
           "case_path": case.relative_to(root).as_posix(),
           "case_sha256": hashlib.sha256(case.read_bytes()).hexdigest(),
           "pdk_path": pdk.relative_to(root).as_posix(),
           "pdk_sha256": hashlib.sha256(pdk.read_bytes()).hexdigest(),
           "private_column": "excluded-value"}
    pq.write_table(pa.Table.from_pylist([row]), root / "data.parquet")
    return root


def test_public_preview_and_fresh_inputs(catalog, tmp_path, capsys):
    args = ["--dataset", str(catalog), "--selection", "all", "--json"]
    assert main(["list", *args]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["format"] == "iclayout-skills-v1" and listing["command"] == "list"
    assert "excluded-value" not in str(listing)
    task, = listing["data"]["tasks"]
    assert task["id"] == "synthetic-circuit"
    assert main(["describe", task["id"], *args]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    assert "checks.toml" not in str(data)
    assert set(data["description"]["inputs"]) == {"description", "netlist"}
    output = tmp_path / "inputs"
    init = ["init", task["id"], *args, "--output"]
    assert main([*init, str(catalog / "bad")]) == 2
    assert main([*init, str(output)]) == 0
    assert (output / "problem.md").read_text() == data["problem"]
    assert not (output / "checks.toml").exists()
    assert main([*init, str(output)]) == 2
    assert main(["describe", "../example", *args]) == 2
    with pytest.raises(SystemExit) as exc:
        main(["init", task["id"], *args])
    assert exc.value.code == 2


def test_fresh_schedule_tracks_incomplete_attempts(catalog, tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text('harness="codex"\nmodel="fixture"\neffort="medium"\nconcurrency=1\n'
                      'repetitions=1\n[dataset]\nsource="public"\nname="all"\n')
    output = tmp_path / "trial"
    args = parser().parse_args(["run", "--config", str(config), "--output", str(output)])
    probes = host_probes()
    args.dry_run = True
    assert run(args, probes=probes)[0]["selection"]["tasks"] == ["synthetic-circuit"]
    assert not output.exists()

    def unavailable(*args):
        raise TimeoutError("synthetic unavailable service")

    args.dry_run = False
    result, code = run(args, probes=probes, boundaries=in_process(
        unavailable, attempt=attempt_boundaries(ServiceFixture())))
    assert code == 1 and result["states"] == {"suspended": 1}
    record = json.loads((output / "experiment.json").read_bytes())
    assert record["config_sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert set(record["skills"]) == {"iclayout-bench", "iclayout-eval"}
    assert all(len(value) == 64 for value in record["skills"].values())
    assert "scoped-fixture-token" not in str(record)
    with pytest.raises(FileExistsError):
        run(args, probes=probes)
    capsys.readouterr()
    report = tmp_path / "report"
    assert main(["report", str(output), "--output", str(report), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["data"]["incomplete"] == 1
    data = json.loads((report / "comparison.json").read_bytes())
    assert data["incomplete"][0]["state"] == "suspended"
    assert data["cells"] == []
    assert data["conditions"][0]["planned"] and data["totals"][0]["mean"] is None
    assert data["tasks"][0]["task_id"] == "synthetic-circuit"
    result_path = output / record["runs"][0]["directory"] / "result.json"
    explicit = tmp_path / "explicit"
    assert main(["report", str(result_path), "--output", str(explicit)]) == 1
    assert json.loads((explicit / "comparison.json").read_bytes())["incomplete"][0]["state"] == "suspended"
    record.pop("schedule_sha256")  # Also validate selections from earlier v1 writers.
    record["selection"]["model"] = "wrong"
    (output / "experiment.json").write_text(json.dumps(record))
    assert main(["report", str(output), "--output", str(tmp_path / "wrong")]) == 2
    record["selection"]["model"] = "fixture"
    record["runs"][0]["identity_sha256"] = "0" * 64
    (output / "experiment.json").write_text(json.dumps(record))
    assert main(["report", str(output), "--output", str(tmp_path / "tampered")]) == 2


def test_explicit_reports_preserve_failures_and_unknown_scores(tmp_path):
    files = []
    for index, (outcome, termination, value) in enumerate([
        ("fail", "completed", 0), ("pass", "budget_exhausted", 0),
        ("error", "infrastructure_error", None),
    ]):
        evaluation = ServiceFixture().result(str(index))
        evaluation.update(outcome=outcome, termination=termination, condition={"model": "fixture"},
                          score=None if value is None else {"method": "layout", "maximum": 100,
                                                          "reference": 100, "value": value})
        path = tmp_path / str(index) / "result.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"format": "participant-result", "state": "finished",
                                    "evaluation": evaluation}))
        files.append(str(path))
    report = tmp_path / "report"
    assert main(["report", *files, "--output", str(report)]) == 1
    data = json.loads((report / "comparison.json").read_bytes())
    assert [r["score"] for r in data["runs"]] == [0, 0, None]
    cell, = data["cells"]
    assert cell["measured"] == cell["decided"] == 2 and cell["candidate_pass_rate"] == .5
    assert cell["wall_seconds"]["sum"] is None
    assert cell["terminations"]["budget_exhausted"] == 1
    assert data["totals"][0]["mean"] is None
    assert main(["report", *files, "--output", str(report)]) == 2
    assert main(["report", *files, files[0], "--output", str(tmp_path / "duplicate")]) == 2


def test_private_contract_is_excluded_even_when_indexed(catalog, capsys):
    case, = catalog.rglob("case.toml")
    case.write_text('distribution="private"\n' + case.read_text())
    row, = pq.read_table(catalog / "data.parquet").to_pylist()
    row["case_sha256"] = hashlib.sha256(case.read_bytes()).hexdigest()
    pq.write_table(pa.Table.from_pylist([row]), catalog / "data.parquet")
    args = ["--dataset", str(catalog), "--selection", "all", "--json"]
    assert main(["list", *args]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["tasks"] == []
    assert main(["describe", row["id"], *args]) == 2
    assert not capsys.readouterr().out


def test_comparison_requires_common_evaluator_context(tmp_path):
    files = []
    for index, (harness, image) in enumerate([
        ("codex", "same"), ("claude-code", "same"), ("claude-code", "different")
    ]):
        evaluation = ServiceFixture().result(str(index))
        evaluation.update(outcome="pass", condition={"harness_id": harness, "model": "synthetic"},
                          tool_identity={"evaluator": {"image_id": image}},
                          score={"method": "layout", "maximum": 100, "reference": 100,
                                 "value": (50, 80, 100)[index]})
        path = tmp_path / str(index) / "result.json"
        path.parent.mkdir()
        path.write_text(json.dumps({"format": "participant-result", "state": "finished",
                                    "evaluation": evaluation, "execution": {"elapsed_seconds": index}}))
        files.append(str(path))
    output = tmp_path / "comparison"
    assert main(["report", *files, "--output", str(output)]) == 0
    report = json.loads((output / "comparison.json").read_bytes())
    assert {c["harness"] for c in report["conditions"]} == {"codex", "claude-code"}
    assert {t["common_tasks"] for t in report["totals"]} == {1}
    assert {t["mean"] for t in report["totals"]} == {50, 80}
    assert len(report["cells"]) == 3 and (output / "cells.csv").exists()


def test_resume_keeps_subset_repetitions_and_history(catalog, tmp_path):
    # Add a second available case to catch an accidental fallback to the full Dataset.
    first, = pq.read_table(catalog / "data.parquet").to_pylist()
    case = catalog / first["case_path"]
    second = case.parent.parent / "other" / case.name
    shutil.copytree(case.parent, second.parent)
    second.write_text(case.read_text().replace("synthetic-circuit", "other-circuit"))
    pq.write_table(pa.Table.from_pylist([
        first, {**first, "id": "other-circuit", "case_path": second.relative_to(catalog).as_posix(),
                "case_sha256": hashlib.sha256(second.read_bytes()).hexdigest()},
    ]), catalog / "data.parquet")
    config = tmp_path / "trial.toml"
    config.write_text('harness="codex"\nmodel="fixture"\neffort="low"\nconcurrency=1\n'
                      'repetitions=2\n[dataset]\nsource="public"\nname="all"\n')
    output = tmp_path / "output"
    base = ["run", "--config", str(config), "--output", str(output)]
    probes = host_probes()

    def unavailable(*args):
        raise TimeoutError("synthetic unavailable service")

    boundaries = in_process(unavailable, attempt=attempt_boundaries(ServiceFixture()))
    launch = parser().parse_args([*base, "--offline", "--case", first["id"], "--image", "fixed"])
    assert run(launch, probes=probes, boundaries=boundaries)[1] == 1
    manifest = (output / "experiment.json").read_bytes()
    later = output / first["id"] / "20990101-010000-000000"
    later.mkdir()
    resume = parser().parse_args([*base, "--resume", "--dry-run"])
    data, code = run(resume, probes=probes)
    assert code == 0 and data["selection"]["tasks"] == [first["id"]]
    resume.dry_run = False
    resume.image = "different"
    with pytest.raises(ValueError, match="identity changed"):
        run(resume, probes=probes, boundaries=boundaries)
    resume.image = None
    progress, code = run(resume, probes=probes, boundaries=boundaries)
    assert code == 1 and progress["scheduled"] == 2
    assert not any(later.iterdir()) and not (output / "other-circuit").exists()
    assert (output / "experiment.json").read_bytes() == manifest
    resume.case = ["other-circuit"]
    with pytest.raises(ValueError, match="omit --case"):
        run(resume, probes=probes)
    resume.case = None
    config.write_text(config.read_text() + "\n")
    with pytest.raises(ValueError, match="original TOML"):
        run(resume, probes=probes)


def _participant_record(path, session, **fields):
    evaluation = ServiceFixture().result(session)
    evaluation.update(termination="completed", condition={"model": "fixture"},
                      score={"method": "layout", "maximum": 100, "reference": 100, "value": 0})
    evaluation.update(fields)
    path.parent.mkdir()
    path.write_text(json.dumps({"format": "participant-result", "state": "finished",
                                "evaluation": evaluation}))
    return path


def test_comparison_groups_per_task_resources_without_merging_incompatible_pdks(tmp_path):
    paths = []
    for harness in ("codex", "claude-code"):
        for task in ("a", "b", "c"):
            sid = harness + task
            resource = task if task != "c" else sid
            paths.append(str(_participant_record(
                tmp_path / sid / "result.json", sid, task_id=task,
                condition={"harness_id": harness, "model": "synthetic"},
                tool_identity={"evaluator": {"image_id": "one"}, "image_id": "solver",
                               "solver_resources": {"pdk": resource}})))
    output = tmp_path / "comparison"
    assert main(["report", *paths, "--output", str(output)]) == 0
    report = json.loads((output / "comparison.json").read_bytes())
    assert len(report["conditions"]) == 2
    assert {t["common_tasks"] for t in report["totals"]} == {2}
    assert len(report["tasks"]) == 4


def test_comparison_separates_provider_errors_from_decisions(tmp_path):
    paths = []
    for category in ("quota_exhausted", "network_transient", "authentication", "harness_configuration",
                     "evaluation_tool_error", "provider_overloaded", "budget_exhausted", "harness_crash"):
        path = _participant_record(tmp_path / category / "result.json", category)
        data = json.loads(path.read_bytes())
        summary = {"score": 0, "outcome": "no_submission", "task_success": False}
        if category == "harness_configuration":
            summary = {"score": None, "outcome": "error", "task_success": None, "evaluation_result": summary}
        if category == "evaluation_tool_error":
            data["evaluation"]["failure_category"] = category
        elif category == "provider_overloaded":
            data["execution"] = {"failure": {"category": category}}
        else:
            summary["failure"] = {"category": category}
        data["summary"] = summary
        path.write_text(json.dumps(data))
        paths.append(str(path))
    output = tmp_path / "report"
    assert main(["report", *paths, "--output", str(output)]) == 1
    report = json.loads((output / "comparison.json").read_bytes())
    assert report["summary"]["errors"] == 6
    assert [r["service_score"] for r in report["runs"]] == [0] * 8
    assert [r["score"] for r in report["runs"]] == [None] * 6 + [0, 0]
    cell, = report["cells"]
    assert cell["service_outcomes"] == {"no_submission": 8}
    assert cell["outcomes"]["error"] == 6 and cell["decided"] == 2
    assert cell["candidate_pass_rate"] == 0


@pytest.mark.parametrize("issue", ["null", "summary", "score", "session", "termination", "failure"])
def test_report_rejects_inconsistent_records_before_writing(tmp_path, capsys, issue):
    path = _participant_record(tmp_path / "input" / "result.json", "trial")
    data = json.loads(path.read_bytes())
    if issue == "null":
        data["evaluation"] = None
    elif issue == "summary":
        data["summary"] = {"score": 70}
    elif issue == "score":
        data["evaluation"]["score"]["value"] = 90
    elif issue == "session":
        data["summary"] = {"session_id": "another"}
    elif issue == "failure":
        data["summary"] = {"failure": "invalid"}
    else:
        data["evaluation"]["termination"] = "infrastructure_error"
    path.write_text(json.dumps(data))
    output = tmp_path / "report"
    assert main(["report", str(path), "--output", str(output), "--json"]) == 2
    streams = capsys.readouterr()
    assert not streams.out and str(path) in streams.err and not output.exists()
