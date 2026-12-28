"""Manage only links to the current distribution's first-party skills."""

from pathlib import Path

from benchmarking.protocol import digest

ROOT = Path(__file__).resolve().parent
CLIENTS = {"codex": ".agents", "claude": ".claude"}
ROLES = {"participant": "iclayout-bench", "evaluator": "iclayout-eval"}


def fingerprints():
    """Identify the available instructions, independently of actual client use."""
    hashes = {}
    for name in ROLES.values():
        folder = ROOT / name
        if not (folder / "SKILL.md").is_file():
            raise ValueError(f"Missing {folder}/SKILL.md. Reinstall ICLayout-Bench.")
        hashes[name] = digest({p.relative_to(folder).as_posix(): digest(p.read_bytes())
                               for p in folder.rglob("*") if p.suffix in {".md", ".toml"}})
    return hashes


def links(action, agent, role, project=None):
    hashes = fingerprints()
    base = (project or Path.home()).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise ValueError("Choose an existing project directory")
    targets = []
    for client, directory in CLIENTS.items():
        if agent not in ("all", client):
            continue
        parent = base / directory / "skills"
        if parent.is_symlink() or parent.parent.is_symlink():
            raise ValueError(f"Refusing to manage links through a symlink under {base / directory}")
        for kind, name in ROLES.items():
            if role not in ("both", kind):
                continue
            target = parent / name
            source = ROOT / name
            if target.is_symlink() and target.readlink() == source:
                state = "linked"
            elif target.is_symlink() or target.exists():
                state = "conflict"
            else:
                state = "absent"
            targets.append({"client": client, "skill": name, "path": str(target), "state": state})

    conflicts = [item["path"] for item in targets if item["state"] == "conflict"]
    if action != "check" and conflicts:
        raise ValueError("Existing installation or unrelated file. Inspect before retrying: "
                         + ", ".join(conflicts))
    for item in targets:
        target = Path(item["path"])
        if action == "install" and item["state"] == "absent":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(ROOT / item["skill"], target_is_directory=True)
            item["state"] = "linked"
        elif action == "uninstall" and item["state"] == "linked":
            if not target.is_symlink() or target.readlink() != ROOT / item["skill"]:
                raise ValueError(f"Installation changed during uninstall: {target}")
            target.unlink()
            item["state"] = "absent"
    return {"links": targets, "skills": hashes}
