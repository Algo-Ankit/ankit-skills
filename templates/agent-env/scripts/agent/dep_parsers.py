"""Manifest parsers for supply_chain.py. Each returns plain dicts or sets so
the gate can compare the base and the branch: name -> spec for dependencies,
and separate maps for package sources (indexes, registries, replacements)."""
import json
import re
import tomllib
from pathlib import PurePosixPath
from urllib.parse import unquote

NPM_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
REQ_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*(.*)$")
PINNED = re.compile(r"^===?\s*[A-Za-z0-9][A-Za-z0-9.+!_-]*$")
USES = re.compile(r"""(?:^|[\s{,])["']?uses["']?\s*:\s*["']?([^"'\s,}#]+)""")
NPM_NON_REGISTRY = re.compile(r"^(npm:|git|github:|gitlab:|bitbucket:|https?:|file:|link:)|^[^@\s][^\s]*/")
PIP_SOURCES = {"-i", "--index-url", "--extra-index-url", "-f", "--find-links", "--trusted-host"}
PIP_INCLUDES = {"-r", "--requirement", "-c", "--constraint"}
URL_HOST = re.compile(r"""(?:git\+)?(?:https?|ssh|git|ftp)s?:/{0,2}(?:[^@/\s"'\]]+@)?(\[[0-9A-Fa-f:.]+\]|[^/\s"':?#\]\\]+)""", re.IGNORECASE)
REGISTRY_TARBALL = re.compile(r"^https://([^/]+)/(?:.*/)?((?:@[^/]+/)?[^/@]+)/-/[^/]+\.tgz$")
YARN_ENTRY = re.compile(r'^"?((?:@[^@/\s"]+/)?[^@\s",]+)@')
YARN_RESOLVED = re.compile(r'^\s+resolved\s+"([^"]+)"')
LOCAL_EDITABLE = re.compile(r"^(\.{1,2}(/|$)|/|file:)")
PIP_HARMLESS = {"--require-hashes", "--no-binary", "--only-binary", "--pre", "--prefer-binary", "--no-index", "--use-feature"}


class ParseError(Exception):
    pass


def norm_py(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def url_hosts(text: str) -> set[str]:
    return {unquote(host).lower().rstrip(".") for host in URL_HOST.findall(text)}


def registry_mismatch(name: str, resolved: str, registries: set[str]) -> bool:
    """True unless the URL is a tarball of this very package on a registry host the repo trusts."""
    match = REGISTRY_TARBALL.match(resolved)
    return not match or match[1].lower() not in registries or unquote(match[2]) != name


def parse_yarn_lock(text: str) -> dict[str, str]:
    """yarn v1 'name@range' entry -> resolved URL."""
    out, key = {}, None
    for line in text.splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":"):
            key = line.rstrip(":").strip()
        elif key and (match := YARN_RESOLVED.match(line)):
            out[key] = match[1]
    return out


def yarn_name(key: str) -> str:
    match = YARN_ENTRY.match(key)
    return match[1] if match else key


def is_requirements(path: str) -> bool:
    p = PurePosixPath(path)
    if p.suffix not in (".txt", ".in"):
        return False
    return "requirements" in p.name or "constraints" in p.name or p.parent.name == "requirements"


def logical_lines(text: str) -> list[str]:
    joined, buf = [], ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        joined.append(buf + line)
        buf = ""
    if buf:
        joined.append(buf)
    return joined


def option(entry: str) -> tuple[str, str]:
    flag, _, value = entry.partition("=") if entry.startswith("--") and "=" in entry.split()[0] else entry.partition(" ")
    return flag.strip(), value.strip()


def parse_requirements(text: str) -> dict:
    """deps: name -> spec; unpinned: entries; sources: index URLs and hosts; includes: -r/-c paths."""
    out = {"deps": {}, "unpinned": [], "sources": set(), "includes": []}
    for line in logical_lines(text):
        entry = re.sub(r"(^|\s)#.*$", "", line).strip()
        entry = re.sub(r"\s--hash[=\s]\S+", "", entry).strip()
        if not entry:
            continue
        if entry.startswith("-"):
            flag, value = option(entry)
            if flag in ("-e", "--editable") and LOCAL_EDITABLE.match(value):
                continue
            if flag in PIP_SOURCES:
                out["sources"].add(value)
            elif flag in PIP_INCLUDES:
                out["includes"].append(value)
            elif flag not in PIP_HARMLESS:
                out["unpinned"].append(entry)
            continue
        match = REQ_NAME.match(entry)
        if not match:
            out["unpinned"].append(entry)
            continue
        spec = match[3].split(";", 1)[0].strip()
        out["deps"][norm_py(match[1])] = spec
        if not PINNED.match(spec):
            out["unpinned"].append(entry)
    return out


def flatten(prefix: str, value, into: dict[str, str]) -> None:
    if isinstance(value, dict):
        for key, inner in value.items():
            flatten(f"{prefix}>{key}" if prefix else key, inner, into)
    else:
        into[prefix] = str(value)


def parse_npm(text: str, path: str) -> dict:
    """deps: name -> spec; overrides: flattened overrides and resolutions."""
    out = {"deps": {}, "overrides": {}}
    if not text.strip():
        return out
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ParseError(f"{path} is not valid JSON: {err}") from err
    for section in NPM_SECTIONS:
        out["deps"].update({k: str(v) for k, v in (data.get(section) or {}).items()})
    for section in (data.get("overrides"), data.get("resolutions"), (data.get("pnpm") or {}).get("overrides")):
        flatten("", section or {}, out["overrides"])
    return out


def non_registry(spec: str) -> bool:
    return bool(NPM_NON_REGISTRY.match(spec.strip())) and not spec.startswith("workspace:")


def parse_npm_lock(text: str, path: str) -> dict[str, dict]:
    """package path -> {resolved, script} from a package-lock.json v2/v3."""
    if not text.strip():
        return {}
    try:
        packages = json.loads(text).get("packages") or {}
    except (json.JSONDecodeError, AttributeError) as err:
        raise ParseError(f"{path} is not a valid package-lock.json: {err}") from err
    return {key: {"resolved": str(meta.get("resolved", "")), "script": bool(meta.get("hasInstallScript")),
                  "name": str(meta.get("name") or key.rsplit("node_modules/", 1)[-1]),
                  "version": str(meta.get("version", "")), "integrity": str(meta.get("integrity", ""))}
            for key, meta in packages.items() if key and isinstance(meta, dict) and not meta.get("link")}


def parse_pyproject(text: str, path: str) -> dict:
    """deps: name -> spec (build requirements included); sources: uv/poetry sources and indexes."""
    out = {"deps": {}, "sources": {}}
    if not text.strip():
        return out
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        raise ParseError(f"{path} is not valid TOML: {err}") from err
    project, tool = data.get("project", {}), data.get("tool", {})
    specs = list(project.get("dependencies", [])) + list(data.get("build-system", {}).get("requires", []))
    for group in list(project.get("optional-dependencies", {}).values()) + list(data.get("dependency-groups", {}).values()):
        specs += [s for s in group if isinstance(s, str)]
    for spec in specs:
        if match := REQ_NAME.match(spec.strip()):
            out["deps"][norm_py(match[1])] = match[3].strip()
    poetry = tool.get("poetry", {})
    for table in [poetry.get("dependencies", {})] + [g.get("dependencies", {}) for g in poetry.get("group", {}).values()]:
        out["deps"].update({norm_py(k): json.dumps(v, sort_keys=True) for k, v in table.items() if k.lower() != "python"})
    uv = tool.get("uv", {})
    out["sources"].update({f"source:{norm_py(k)}": json.dumps(v, sort_keys=True) for k, v in uv.get("sources", {}).items()})
    for index in list(uv.get("index", [])) + list(poetry.get("source", [])):
        if isinstance(index, dict) and index.get("url"):
            out["sources"][f"index:{index['url']}"] = index["url"]
    return out


def parse_gomod(text: str) -> dict:
    """deps: module -> version (indirect included); replaces: module -> target."""
    out = {"deps": {}, "replaces": {}}
    block = None
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        opened = re.match(r"^(require|replace)\s*\($", line)
        if opened:
            block = opened[1]
            continue
        if block and line == ")":
            block = None
            continue
        words = line.split()
        kind = block
        if not block and words and words[0] in ("require", "replace"):
            kind, words = words[0], words[1:]
        if kind == "require" and len(words) == 2:
            out["deps"][words[0]] = words[1]
        elif kind == "replace" and "=>" in words:
            arrow = words.index("=>")
            out["replaces"][" ".join(words[:arrow])] = " ".join(words[arrow + 1:])
    return out


def parse_actions(text: str) -> set[str]:
    refs = set()
    for line in text.splitlines():
        for match in USES.finditer(line):
            if not match[1].startswith("./"):
                refs.add(match[1])
    return refs
