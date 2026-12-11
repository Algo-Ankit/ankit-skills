"""Validates skills and plugin manifests so a broken skill never ships.

Checks: every skills/*/SKILL.md has YAML frontmatter with a kebab-case name
matching its folder and a description under 1024 characters; every manifest
lists only existing skills; both plugin manifests list the same skills; no
new docs use em dashes. Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
EM_DASH_FREE = ["skills/agent-env-setup", "skills/correction-to-check", "skills/evidence-review",
                "skills/night-handoff", "skills/overnight-run", "skills/agent-loop", "skills/write-intent",
                "skills/prove-it", "skills/loop-retro", "skills/address-feedback", "skills/shape-idea", "OPERATING_MODEL.md", "docs/agent-env", "templates/agent-env",
                "ENGINEERING_PRINCIPLES.md"]


def frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    fields = {}
    for line in text[4:end].splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields


def main() -> int:
    errors: list[str] = []
    skill_dirs = sorted(p.parent for p in ROOT.glob("skills/*/SKILL.md"))
    for directory in skill_dirs:
        fields = frontmatter((directory / "SKILL.md").read_text(encoding="utf-8"))
        name, description = fields.get("name", ""), fields.get("description", "")
        rel = directory.relative_to(ROOT)
        if not NAME_RE.match(name) or len(name) > 64:
            errors.append(f"{rel}: name must be kebab-case, max 64 chars")
        if name != directory.name:
            errors.append(f"{rel}: name '{name}' must match folder '{directory.name}'")
        if not description or len(description) > 1024:
            errors.append(f"{rel}: description must be 1 to 1024 chars")

    listed = {}
    for manifest in ("plugin.json", ".claude-plugin/plugin.json"):
        data = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
        listed[manifest] = sorted(data.get("skills", []))
        for entry in data.get("skills", []):
            if not (ROOT / entry / "SKILL.md").is_file():
                errors.append(f"{manifest}: lists missing skill {entry}")
    if len({tuple(v) for v in listed.values()}) > 1:
        errors.append("plugin.json and .claude-plugin/plugin.json list different skills")
    on_disk = sorted(f"./{d.relative_to(ROOT).as_posix()}" for d in skill_dirs)
    if listed["plugin.json"] != on_disk:
        errors.append(f"plugin.json skills {listed['plugin.json']} != skills on disk {on_disk}")

    for target in EM_DASH_FREE:
        path = ROOT / target
        files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file()]
        for file in files:
            if "—" in file.read_text(encoding="utf-8", errors="ignore"):
                errors.append(f"{file.relative_to(ROOT)}: contains an em dash")

    for error in errors:
        print(error)
    print(f"validate_skills: {len(skill_dirs)} skills, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
