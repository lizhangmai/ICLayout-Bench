"""Real isolated negative control. No model or reference design is used."""

import json
import os
import sys

import pytest
import tomli_w

from benchmarking.eda.images import DEFAULT_IMAGE
from benchmarking.skills.cli import main

pytestmark = pytest.mark.integration

# The controller has only the scoped client. Produce a syntactically valid GDS
# with the requested top cell but no devices, then submit it for real judging.
CONTROLLER = '''
import os
import subprocess
import sys

from benchmarking.client import Client, ClientError

client = Client(os.environ["ICLAYOUT_BENCH_ENDPOINT"], os.environ["ICLAYOUT_BENCH_TOKEN"])
sid = os.environ["ICLAYOUT_BENCH_SESSION"]
assert sys.stdin.read().strip()
assert "process-feedback" in client.session(sid)["capabilities"]
program = """
import gdstk, json
from pathlib import Path
task = json.loads(Path('/protocol/task.json').read_text())
output = Path(task['output']['path'])
output.parent.mkdir(parents=True, exist_ok=True)
library = gdstk.Library()
cell = library.new_cell(task['output']['top_cell'])
cell.add(gdstk.rectangle((0, 0), (1, 1)))
library.write_gds(str(output))
print(output.relative_to('/workspace'))
"""
cli = [sys.executable, "-m", "benchmarking.client"]
path = subprocess.check_output(cli + ["exec", "--key", "generate", "--seconds", "60",
                                      "python - <<'PY'\\n" + program + "\\nPY"], text=True).strip()
try:
    client.submit(sid, "wrong.gds", key="wrong-path")
except ClientError as error:
    assert error.code == "invalid_submission_path"
else:
    raise AssertionError("Undeclared path accepted")
subprocess.run(cli + ["check", "--key", "feedback", "--seconds", "180"], check=False)
assert client.session(sid)["diagnostics"]["completed"] == 1
receipt = client.submit(sid, path, key="submit")
assert client.session(sid)["last_submission"]["candidate_sha256"] == receipt["candidate_sha256"]
'''


def test_public_skill_workflow(tmp_path, capsys):
    dataset = os.environ.get("ICLAYOUT_BENCH_DATASET")
    if not dataset:
        pytest.skip("Requires the public Dataset and an open EDA image")
    case = os.environ.get("ICLAYOUT_BENCH_CASE", "freepdk45.nangate45-pdk.NAND2_X1")
    image = os.environ.get("ICLAYOUT_BENCH_TEST_IMAGE", DEFAULT_IMAGE)
    config = tmp_path / "control.toml"
    config.write_text(tomli_w.dumps({
        "harness": "command", "model": "synthetic-negative-control", "effort": "off",
        "repetitions": 1, "concurrency": 1, "tasks": [case],
        "dataset": {"source_env": "ICLAYOUT_BENCH_DATASET", "name": "all"},
        "scheme": {"version": "protocol-fixture", "launch": {
            "command": [sys.executable, "-c", CONTROLLER], "files": []}},
    }))
    output = tmp_path / "experiment"
    args = ["run", "--config", str(config), "--image", image, "--output", str(output), "--json"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["data"]["states"] == {"finished": 1}
    run, = output.rglob("result.json")
    record = json.loads(run.read_bytes())
    assert record["summary"]["harness_error"] is None
    assert record["evaluation"]["termination"] == "completed"
    assert record["evaluation"]["outcome"] == "fail"
    assert record["evaluation"]["diagnostics"]["completed"] == 1
    assert record["evaluation"]["submission"]["candidate_sha256"]
    assert record["evaluation"]["score"]["value"] == 0
    # A finished slot is verified and skipped, even without repeating --image or --case.
    assert main(["run", "--config", str(config), "--output", str(output), "--resume"]) == 0
    assert json.loads(run.read_bytes()) == record
    report = tmp_path / "report"
    assert main(["report", str(output), "--output", str(report)]) == 0
    comparison = json.loads((report / "comparison.json").read_bytes())
    assert comparison["cells"][0]["mean"] == 0
    row, = comparison["runs"]
    assert row["process_checks"] == 1 and row["model_requests"] is None
    assert row["candidate_sha256"] == record["evaluation"]["submission"]["candidate_sha256"]
    assert row["benchmark_commit"] == record["identity"]["benchmark"]["commit"]
