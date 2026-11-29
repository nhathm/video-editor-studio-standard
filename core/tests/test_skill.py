"""The skill files themselves: shell and full descriptions stay identical, eval cases load (ADR 050)."""
import json
import re

import pytest

from nve.paths import INSTALL_ROOT

SKILL = INSTALL_ROOT / "skills" / "nve"
EVALS = INSTALL_ROOT / "evals"
SETTINGS = {"tags", "max_turns", "timeout_seconds", "allowed_tools"}


def _frontmatter(path):
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert m, f"{path} has no front matter"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


def test_shell_and_full_skill_trigger_the_same_way():
    shell = _frontmatter(INSTALL_ROOT / "shells" / "nve" / "SKILL.md")
    full = _frontmatter(SKILL / "SKILL.md")
    assert shell["name"] == full["name"] == "nve"
    assert shell["description"] == full["description"]
    assert len(full["description"]) <= 1024


def _cases():
    return sorted(p for p in EVALS.iterdir() if p.is_dir() and p.name != "results") if EVALS.is_dir() else []


@pytest.mark.parametrize("case", _cases(), ids=lambda p: p.name)
def test_eval_case_is_well_formed(case):
    yaml = pytest.importorskip("yaml")
    assert re.fullmatch(r"[a-z][a-z0-9-]*", case.name)
    prompt = (case / "prompt.md").read_text(encoding="utf-8")
    settings = yaml.safe_load(re.match(r"---\n(.*?)\n---\n", prompt, re.S).group(1))
    assert set(settings) <= SETTINGS, set(settings) - SETTINGS
    body = prompt.split("---\n", 2)[2].strip()
    assert body
    cy = yaml.safe_load((case / "case.yaml").read_text(encoding="utf-8"))
    assert cy["schema_version"] == "1.1" and cy["name"] == case.name and cy["expected_outcome"].strip()
    graders = sorted((case / "graders").glob("*.md"))
    assert graders
    for g in graders:
        head = yaml.safe_load(re.match(r"---\n(.*?)\n---\n", g.read_text(encoding="utf-8"), re.S).group(1))
        assert head["type"] == "llm" and head["weight"] == 1, g
    files = re.search(r"^Input files: (.+)$", body, re.M)
    if files:
        assert cy["context"]["scaffold_script"] == "place-files.sh"
        for name in files.group(1).split(", "):
            assert (case / "files" / name).is_file(), name


@pytest.mark.skipif(not EVALS.is_dir(), reason="no evals in this install")
def test_trigger_queries_cover_both_sides():
    q = json.loads((EVALS / "trigger-queries.json").read_text(encoding="utf-8"))
    assert len(q) >= 8 and all(set(x) == {"query", "should_trigger"} for x in q)
    assert sum(x["should_trigger"] for x in q) >= 4 and sum(not x["should_trigger"] for x in q) >= 4
