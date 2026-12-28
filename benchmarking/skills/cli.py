"""Install official skills, browse a public Dataset and manage local experiments."""

import argparse
import json
import math
import platform
import subprocess
import sys
import tomllib
from contextlib import redirect_stdout
from importlib.metadata import version
from pathlib import Path

from benchmarking.eda.images import tool_image
from benchmarking.participants.harnesses.contracts import HARNESSES
from benchmarking.protocol import digest
from benchmarking.skills.installation import CLIENTS, ROLES, links
from benchmarking.version import package_version


def doctor(args):
    """Probe the local open EDA runtime without pulling images or starting a solve."""
    from benchmarking.participants.harnesses.registry import get

    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("--timeout must be finite and positive")
    image = tool_image(args.image)
    probes = [
        ("host", [sys.executable, "-m", "benchmarking.eda", "doctor"],
         "Use Linux x86-64 with Python 3.12+, Git and access to the Docker daemon."),
        ("python", [sys.executable, "-c",
                    "import datasets, huggingface_hub, yaml, tomli_w, zstandard, markdown_it, dotenv"],
         "Reinstall iclayout-bench and its dependencies in the active Python environment."),
        ("ciel", [sys.executable, "-c", "import ciel.manage, httpx; httpx.Client().close()"],
         "Check Ciel dependencies and HTTP proxy settings before preparing Ciel PDKs."),
        ("bubblewrap", ["bwrap", "--unshare-all", "--share-net", "--ro-bind", "/", "/", "true"],
         "Install Bubblewrap and enable unprivileged user namespaces for the runner."),
        ("image", ["docker", "image", "inspect", "--format", "{{.Id}}", "--", image],
         "Pull or build a compatible EDA image and select it with --image."),
    ]
    if args.harness:
        executable = get(args.harness).METADATA.executable
        probes.append((args.harness, [executable, "--version"],
                       f"Install {executable} on PATH and check its --version command."))
    checks = []
    for name, argv, fix in probes:
        try:
            result = subprocess.run(argv, timeout=args.timeout, capture_output=True, text=True,
                                    stdin=subprocess.DEVNULL, check=True)
            checks.append({"name": name, "ok": True, "detail": result.stdout.strip()})
        except (OSError, subprocess.SubprocessError) as error:
            detail = error.stderr if isinstance(error, subprocess.CalledProcessError) else None
            checks.append({"name": name, "ok": False,
                           "detail": (detail or str(error)).strip().splitlines()[-1], "fix": fix})
    try:
        benchmark = package_version()
    except (OSError, subprocess.SubprocessError):
        # A checkout without Git still needs an actionable host diagnostic.
        benchmark = {"version": version("iclayout-bench"), "commit": None}
    return {"benchmark": benchmark, "python": platform.python_version(),
            "image": image, "checks": checks}


def browse(args):
    from benchmarking.files import read_file
    from benchmarking.tasks.contract import load_task
    from benchmarking.tasks.dataset import case_location, load_dataset

    dataset = load_dataset(args.dataset, revision=args.revision, local_files_only=args.offline)
    rows, paths = dataset.native_cases(args.selection)
    metadata = {"dataset": dataset.identity, "selection": args.selection,
                "index_sha256": digest(rows.to_list())}
    tasks = []
    for name, path in paths.items():
        if args.command != "list" and name != args.task:
            continue
        case = tomllib.loads(read_file(path.parent, path.name).decode())
        if (case.get("distribution", "public") != "public"
                or (case.get("qualification") or {}).get("reference") is not None):
            continue
        entry = {"id": name, **case_location(path), "title": case["title"],
                 "hours": case["task"].get("hours"), "in_core": case["in_core"]}
        if args.command == "list":
            tasks.append(entry)
            continue
        task = load_task(path)
        data = {**metadata, "task": entry, "problem": task.problem,
                "description": task.solver_description(), "task_sha256": task.digest}
        if args.command == "init":
            if args.output.resolve().is_relative_to(dataset.root):
                raise ValueError("Choose --output outside the Dataset")
            task.materialize(args.output)
            data["inputs"] = str(args.output.resolve())
        return data
    if args.command != "list":
        raise ValueError("Unknown public task. Use a full ID from list with the same --selection.")
    return {**metadata, "tasks": tasks}


def parser():
    root = argparse.ArgumentParser(prog="python -m benchmarking.skills", description=__doc__, allow_abbrev=False)
    commands = root.add_subparsers(dest="command", required=True)

    def add(name, help_text):
        command = commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)
        command.add_argument("--json", action="store_true", help="Emit one versioned JSON object")
        return command

    for name in ("install", "check", "uninstall"):
        cmd = add(name, f"{name.capitalize()} discovery links for this installation")
        cmd.add_argument("--agent", choices=(*CLIENTS, "all"), required=True)
        cmd.add_argument("--project", type=Path, help="Existing project directory (default: user home)")
        cmd.add_argument("--role", choices=(*ROLES, "both"), default="both")

    cmd = add("doctor", "Check the local runner, open EDA image and optional native CLI")
    cmd.add_argument("--image")
    cmd.add_argument("--harness", choices=[name for name in HARNESSES if name != "command"])
    cmd.add_argument("--timeout", type=float, default=20, help="Seconds per probe")

    for name, message in (("list", "List public tasks"), ("describe", "Show solver-visible requirements"),
                          ("init", "Stage declared solver inputs for offline inspection")):
        cmd = add(name, message)
        cmd.add_argument("--dataset", required=True, help="Public Dataset directory or repository ID")
        cmd.add_argument("--revision")
        cmd.add_argument("--offline", action="store_true")
        cmd.add_argument("--selection", choices=("core", "all"), default="core")
        if name != "list":
            cmd.add_argument("task", help="Full case ID")
        if name == "init":
            cmd.add_argument("--output", required=True, type=Path)

    cmd = add("run", "Run or resume one local TOML condition")
    cmd.add_argument("--config", required=True, type=Path)
    cmd.add_argument("--output", required=True, type=Path)
    cmd.add_argument("--case", action="append", help="Repeat to select multiple configured tasks")
    cmd.add_argument("--resume", action="store_true", help="Reuse only the recorded schedule at --output")
    cmd.add_argument("--image")
    cmd.add_argument("--offline", action="store_true", help="Use only cached Dataset files")
    cmd.add_argument("--dry-run", action="store_true", help="Resolve the selection without launching")

    cmd = add("report", "Compare recorded experiments or explicit participant result.json files")
    cmd.add_argument("inputs", nargs="+", type=Path)
    cmd.add_argument("--output", required=True, type=Path)
    return root


def execute(args):
    if args.command in ("install", "check", "uninstall"):
        data = links(args.command, args.agent, args.role, args.project)
        expected = "absent" if args.command == "uninstall" else "linked"
        return data, int(any(item["state"] != expected for item in data["links"]))
    if args.command == "doctor":
        data = doctor(args)
        return data, int(any(not check["ok"] for check in data["checks"]))
    if args.command == "run":
        from benchmarking.skills.experiment import run

        return run(args)
    if args.command == "report":
        from benchmarking.skills.experiment import report

        return report(args.inputs, args.output)
    return browse(args), 0


def display(data):
    if "links" in data:
        for item in data["links"]:
            print(item["state"], item["path"])
    elif "checks" in data:
        print("Bench", data["benchmark"]["version"], "Python", data["python"], "Image", data["image"])
        for item in data["checks"]:
            print("OK" if item["ok"] else "FAIL", item["name"], item["detail"], item.get("fix", ""))
    elif "tasks" in data:
        print(len(data["tasks"]), "public tasks in", data["selection"])
        for task in data["tasks"]:
            print(task["id"], task["process"], task["title"], f"({task['hours']} h)", sep="\t")
    elif "problem" in data:
        print(data["problem"])
        print(json.dumps(data["description"], indent=2, ensure_ascii=False))
        if "inputs" in data:
            print("Staged inputs in", data["inputs"])
    elif "terminal" in data:
        print(f"Report in {data['output']} covering {data['conditions']} conditions, "
              f"{data['terminal']} terminal runs, {data['errors']} errors and "
              f"{data['incomplete']} unfinished runs.")
    elif "experiment" in data:
        print(data["scheduled"], "scheduled runs in", data["experiment"])
        for state, count in data["states"].items():
            print(state, count)
    else:
        print("Dry run for", data["output"])
        print(json.dumps(data["selection"], indent=2, ensure_ascii=False))


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        with redirect_stdout(sys.stderr):
            data, code = execute(args)
        if args.json:
            print(json.dumps({"format": "iclayout-skills-v1", "command": args.command,
                              "ok": code == 0, "data": data}, allow_nan=False))
        else:
            display(data)
        return code
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError,
            subprocess.SubprocessError) as error:
        print(f"{args.command} failed: {error}", file=sys.stderr)
        return 2
