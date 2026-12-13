"""Validates skills and plugin manifests so a broken skill never ships.

Checks: every skills/*/SKILL.md has YAML frontmatter with a kebab-case name
matching its folder and a description under 1024 characters; every manifest
lists only existing skills; each plugin manifest lists exactly its own skills
and the marketplace lists every plugin.
Em dashes are a banned pattern in .agent/banned-patterns.tsv. Standard library only.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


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
    skill_dirs = sorted(p.parent for p in [*ROOT.glob("skills/*/SKILL.md"), *ROOT.glob("plugins/*/skills/*/SKILL.md")])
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

    manifests = {Path(".claude-plugin/plugin.json"): ROOT / "skills"}
    manifests.update({m.relative_to(ROOT): m.parent.parent / "skills" for m in ROOT.glob("plugins/*/.claude-plugin/plugin.json")})
    for manifest, skills_root in manifests.items():
        base = (ROOT / manifest).parent.parent
        data = json.loads((ROOT / manifest).read_text(encoding="utf-8"))
        listed = sorted(data.get("skills", []))
        for entry in listed:
            if not (base / entry / "SKILL.md").is_file():
                errors.append(f"{manifest}: lists missing skill {entry}")
        on_disk = sorted(f"./{d.relative_to(base).as_posix()}" for d in skill_dirs if d.parent == skills_root)
        if listed != on_disk:
            errors.append(f"{manifest}: skills {listed} != skills on disk {on_disk}")
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    sources = sorted((ROOT / p["source"]).resolve() for p in market.get("plugins", []))
    if sources != sorted((ROOT / m).parent.parent.resolve() for m in manifests):
        errors.append(".claude-plugin/marketplace.json must list exactly one plugin per manifest")

    for error in errors:
        print(error)
    print(f"validate_skills: {len(skill_dirs)} skills, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
