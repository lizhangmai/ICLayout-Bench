"""Run with isolated Python and the distribution installed from a built wheel."""

import json
import os
import subprocess
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path

import benchmarking
from benchmarking.version import package_version


def main():
    installed = distribution("iclayout-bench")
    assert Path(benchmarking.__file__).resolve() == installed.locate_file("benchmarking/__init__.py").resolve()
    identity = package_version()
    assert identity == {"version": installed.version, "commit": os.environ["GITHUB_SHA"]}, identity

    with tempfile.TemporaryDirectory() as project:
        def invoke(module, *args):
            return subprocess.check_output([sys.executable, "-I", "-m", module, *args], cwd=project)

        invoke("benchmarking.run", "--help")
        for action in ("install", "check", "uninstall"):
            response = json.loads(invoke("benchmarking.skills", action, "--agent", "all",
                                         "--project", ".", "--json"))
            assert response["format"] == "iclayout-skills-v1" and response["ok"]
            for directory in (".agents", ".claude"):
                for name in ("iclayout-bench", "iclayout-eval"):
                    path = Path(project) / directory / "skills" / name
                    if action == "uninstall":
                        assert not path.exists() and not path.is_symlink()
                        continue
                    assert path.is_symlink() and (path / "SKILL.md").is_file()
                    assert any((path / "references").glob("*.md"))
                    if name == "iclayout-eval":
                        for harness in ("codex", "claude-code"):
                            assert (path / "assets" / f"{harness}.toml").is_file()
    print("Wheel identity, runner and both skill installations verified", identity)


if __name__ == "__main__":
    main()
