"""Run a declared testbench with a locally netlisted schematic."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path


def run_fixture(inputs, recipe, circuit, output, *, resources=Path("/resources")):
    """Stage the simulator's include files and run ngspice in a fresh directory."""
    output = output.resolve()
    circuit = re.sub(r"(?im)^\s*\.end[ \t]*$", "", circuit)
    support = None
    if recipe.get("support"):
        support = resources / "support" / recipe["support"]
        if not support.is_dir():
            raise ValueError(f"Missing testbench model resources: {support}")
    if recipe.get("libraries"):
        pdk = Path(os.environ["PDK_PATH"]).resolve(strict=True)
        for name in recipe["libraries"]:
            library = (pdk / name).resolve(strict=True)
            if not library.is_relative_to(pdk) or not library.is_file():
                raise ValueError(f"Invalid testbench library: {name}")
            circuit += f'\n.include "{library}"\n'
    output.mkdir(parents=True, exist_ok=False)
    (output / f"{recipe['circuit']}.spice").write_text(circuit)
    (output / "parameters.spice").write_text(
        "".join(f".param {name}={value:.17g}\n" for name, value in recipe.get("values", {}).items())
    )
    for alias, role in recipe["files"].items():
        contents = Path(inputs[role]).read_text()
        if support is not None:
            contents = contents.replace("/workspace/support/", f"{support}/")
            contents = re.sub(r'(?<![\w/.-])support/', f"{support}/", contents)
        filename = ".spiceinit" if alias == "startup" else f"{alias}.spice"
        (output / filename).write_text(contents)
    environment = {**os.environ, "SPICE_USERINIT_DIR": str(output),
                   "OMP_NUM_THREADS": "1", "OMP_THREAD_LIMIT": "1"}
    if recipe.get("compatibility"):
        with (output / ".spiceinit").open("a") as startup:
            startup.write(f"\nset ngbehavior={recipe['compatibility']}\n")
    result = subprocess.run(
        ["ngspice", "-b", "-o", "ngspice.log", "deck.spice"], cwd=output, env=environment, check=False
    )
    print(output / "ngspice.log")
    return result.returncode


def main():
    inputs = json.loads(Path("/protocol/task.json").read_text())["inputs"]
    fixtures = json.loads(Path(inputs["testbench_setup"]).read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=sorted(fixtures), required=len(fixtures) != 1)
    parser.add_argument("--netlist", required=True, type=Path, help="SPICE exported from the schematic")
    parser.add_argument("--output", required=True, type=Path, help="New directory for this simulation")
    args = parser.parse_args()
    recipe = fixtures[args.fixture or next(iter(fixtures))]
    return run_fixture(inputs, recipe, args.netlist.read_text(), args.output)


if __name__ == "__main__":
    raise SystemExit(main())
