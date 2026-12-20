"""Prepare reviewed tool support; optionally compile Verilog-A with OpenVAF."""

import argparse
import json
import tomllib
from pathlib import Path

from benchmarking.eda.images import tool_image
from benchmarking.eda.resources.cache import bind_resources, cached_resources
from benchmarking.evidence.bundles import publish_bundle
from benchmarking.execution.tools.docker import DockerTool
from benchmarking.files import Asset, ReadOnlyMount, keys, read_file, relative


def _profile_local_paths(profile):
    paths = [spec["path"] for spec in profile.get("local_files", {}).values()]
    for spec in (profile.get("files", {}) | profile.get("compile_files", {})).values():
        paths.extend(edit[key] for edit in spec.get("replace", []) for key in ("old_file", "new_file") if key in edit)
    return {relative(path, "manifest resource file") for path in paths}


def manifest_local_paths(manifest):
    """Inventory files beside a PDK manifest for portable static copying."""
    paths = set().union(*(_profile_local_paths(p) for p in manifest.get("profiles", {}).values()))
    paths.update(relative(n["path"], "manifest notice file") for n in manifest.get("notices", {}).values()
                 if "path" in n)
    paths.update(relative(n["path"], "manifest Agent file")
                 for n in manifest.get("agent", {}).get("local_files", {}).values())
    paths.update(relative(n["path"], "manifest control file")
                 for n in manifest.get("runtime", {}).get("control_files", {}).values() if isinstance(n, dict))
    return tuple(sorted(paths))


def load_profile(spec: str) -> Asset:
    """Resolve a manifest#profile reference to its canonical JSON bytes."""
    path, sep, name = spec.partition("#")
    if not sep or not name:
        raise ValueError(f"Support profile must name a manifest profile: {spec}#<name>")
    path = Path(path).absolute()
    manifest = tomllib.loads(read_file(path.parent, path.name).decode())
    keys(manifest, {"source", "profiles"}, {"agent", "notices", "backends"}, "support manifest")
    if name not in manifest["profiles"]:
        raise ValueError(f"Unknown support profile: {name}")
    profile = manifest["profiles"][name]
    if not isinstance(profile, dict):
        raise TypeError(f"Support profile must be a table: {name}")
    data = {"source": manifest["source"], **profile}
    return Asset((json.dumps(data, indent=2, sort_keys=True) + "\n").encode(), "json")


def prepare_support(source: Path | None, profile: str, destination: Path, *,
                    compiler_image: str | None = None) -> str:
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"Support destination exists: {destination}")
    shared = prepare_support_cache(source, profile, compiler_image=compiler_image,
                                   diagnostics=destination.with_name(destination.name + ".failed"))
    bind_resources(shared, destination)
    from benchmarking.evidence.bundles import load_bundle

    return load_bundle(shared).manifest.sha256


def prepare_support_cache(source: Path | None, profile: str, *,
                          compiler_image: str | None = None,
                          diagnostics: Path) -> Path:
    """Return shared runtime resources without creating a per-case binding directory."""
    raw = load_profile(profile)
    data = json.loads(raw.content)
    local_targets = set(data.get("local_files", {}))
    if local_targets & (data.get("files", {}).keys() | data.get("compile_files", {}).keys() | data.get("generated", {}).keys()):
        raise ValueError("A support target cannot have both local and generated/installed owners")
    recipe = {"profile": data}
    if data["source"].get("kind") == "python-package":
        from benchmarking.eda.resources.installation import prepare_package_resources

        source, recipe["package_image"] = prepare_package_resources(
            data["source"], data.get("files", {}) | data.get("compile_files", {}), tool_image(compiler_image))
    elif data["source"].get("kind") == "ciel":
        from benchmarking.eda.resources.installation import prepare_installation

        source = prepare_installation(data["source"])
    else:
        source = source.absolute()
    builds = data.get("compile", [])
    compiler = DockerTool(tool_image(compiler_image), ["openvaf", "--version"], 180) if builds else None
    manifest_root = Path(profile.partition("#")[0]).absolute().parent
    local_files = {name: read_file(manifest_root, name) for name in _profile_local_paths(data)}
    if local_files:
        recipe["local_files_sha256"] = {name: Asset(content, "binary").sha256 for name, content in local_files.items()}
    if compiler:
        recipe["compiler"] = compiler.identity

    def build(stage):
        compile_inputs, mounts = {}, {}
        for name, spec in (data.get("files", {}) | data.get("compile_files", {})).items():
            if not spec.get("replace"):
                if name in data.get("compile_files", {}):
                    compile_inputs[name] = ReadOnlyMount(source / spec["path"], raw)
                else:
                    mounts[name] = str(source / spec["path"])
                continue
            asset = Asset((source / spec["path"]).read_bytes(), spec["format"])
            for edit in spec.get("replace", []):
                if ("old" in edit) == ("old_file" in edit):
                    raise ValueError("Support replacement requires exactly one of old or old_file")
                if ("new" in edit) == ("new_file" in edit):
                    raise ValueError("Support replacement requires exactly one of new or new_file")
                old = local_files[edit["old_file"]] if "old_file" in edit else edit["old"].encode()
                new = local_files[edit["new_file"]] if "new_file" in edit else edit["new"].encode()
                if not old or asset.content.count(old) != 1:
                    raise ValueError(f"Support replacement must match exactly once: {spec['path']}")
                asset = Asset(asset.content.replace(old, new), asset.format)
            if name in data.get("compile_files", {}):
                compile_inputs[name] = asset
                continue
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(asset.content)
        for name, spec in data.get("local_files", {}).items():
            target = stage / relative(name, "support target")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(local_files[spec["path"]])
        for name, spec in data.get("generated", {}).items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(spec["content"])
        for job in builds:
            command = ["openvaf", "--target_cpu", "generic", *[f"-D{x}" for x in job["defines"]],
                       "-o", "compiled.osdi", job["source"]]
            result = compiler.run(command, compile_inputs, {"compiled.osdi": "osdi"})
            if result.reason or result.returncode != 0:
                publish_bundle({"profile.json": raw, **{f"logs/{k}": a for k, a in result.evidence.items()}},
                               {"compiler": compiler.identity, "reason": result.reason}, diagnostics)
                raise ValueError(f"OpenVAF compilation failed; diagnostics: {diagnostics}")
            target = stage / job["output"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(result.files["compiled.osdi"].content)

        return mounts

    return cached_resources("profiles", recipe, build, bindings={"source_root": str(source)})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", help="Checkout source; omitted for ciel profiles")
    parser.add_argument("profile", help="Manifest profile reference, e.g. tasks/ihp-sg13g2/pdk.toml#klayout")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--compiler-image", default=tool_image())
    args = parser.parse_args(argv)
    print(prepare_support(args.source, args.profile, args.destination, compiler_image=args.compiler_image))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
