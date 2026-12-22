"""Contributor docs stay true: every path and link in CONTRIBUTING.md's map resolves."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
CONTRIBUTING = ROOT / "CONTRIBUTING.md"

LINK = re.compile(r"\]\(([^)\s]+)\)")
CODE = re.compile(r"`([^`]+)`")


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else None]


def _slug(heading: str) -> str:
    """GitHub's anchor for a Markdown heading."""
    slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return slug.replace(" ", "-")


def _anchors(path: Path) -> set:
    return {_slug(line.lstrip("#")) for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")}


def _check_link(target: str, base: Path) -> str | None:
    if target.startswith(("http://", "https://", "mailto:")):
        return None
    file_part, _, anchor = target.partition("#")
    path = (base / file_part).resolve() if file_part else CONTRIBUTING
    if not path.exists():
        return f"{target}: no such file"
    if anchor and anchor not in _anchors(path):
        return f"{target}: no heading with anchor #{anchor}"
    return None


def test_where_things_live_paths_exist():
    section = _section(CONTRIBUTING.read_text(encoding="utf-8"), "Where things live")
    paths = [span for span in CODE.findall(section) if "/" in span]
    assert len(paths) >= 20, "the map should name the simulation layer's code paths"
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert missing == [], f"paths in the CONTRIBUTING map that do not exist: {missing}"


def test_where_things_live_covers_every_simulation_package():
    section = _section(CONTRIBUTING.read_text(encoding="utf-8"), "Where things live")
    mapped = " ".join(CODE.findall(section))
    skip = {"tests", "fixtures", "examples", "__pycache__",
            # older planner-side demonstrations, documented in README and docs/
            "timeline_emitter", "commitment_change", "readiness_benchmark"}
    packages = sorted(p.name for p in (ROOT / "simulation").iterdir() if p.is_dir() and p.name not in skip)
    unmapped = [name for name in packages if f"simulation/{name}/" not in mapped]
    assert unmapped == [], f"simulation packages missing from the CONTRIBUTING map: {unmapped}"


def test_contributing_relative_links_resolve():
    text = CONTRIBUTING.read_text(encoding="utf-8")
    problems = [p for p in (_check_link(t, ROOT) for t in LINK.findall(text)) if p]
    assert problems == [], problems


def test_artefact_commands_name_real_scripts():
    section = _section(CONTRIBUTING.read_text(encoding="utf-8"), "Rules for simulation changes")
    scripts = set(re.findall(r"python (\S+\.py)", section))
    assert {"simulation/register/check.py", "simulation/query/build.py",
            "simulation/agents/run_groups.py"} <= scripts
    missing = [s for s in sorted(scripts) if not (ROOT / s).exists()]
    assert missing == [], missing


def test_readme_repository_layout_paths_exist_and_cover_packages():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = _section(readme, "Repository layout")
    block_match = re.search(r"```text\n(.*?)\n```", section, re.DOTALL)
    assert block_match is not None, "README Repository layout must contain a ```text block"
    entries = [line.split()[0] for line in block_match.group(1).splitlines() if line.strip()]
    assert entries, "README Repository layout block must not be empty"

    missing = [entry for entry in entries if not (ROOT / entry).exists()]
    assert missing == [], f"paths in README Repository layout that do not exist: {missing}"

    listed = set(entries)
    uncovered = []
    for parent in ("packages", "services", "simulation", "apps"):
        for child in sorted((ROOT / parent).iterdir()):
            if child.is_dir() and child.name != "__pycache__":
                rel = f"{parent}/{child.name}/"
                if rel not in listed:
                    uncovered.append(rel)
    assert uncovered == [], f"top-level packages missing from README Repository layout: {uncovered}"
    assert "CONTRIBUTING.md" in section
