"""Regression coverage for the scheduled digest workflow.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _workflow() -> dict:
    return yaml.safe_load(
        (ROOT / ".github" / "workflows" / "digest.yml").read_text(encoding="utf-8")
    )


def _step(name: str) -> str:
    steps = _workflow()["jobs"]["digest"]["steps"]
    return next(s["run"] for s in steps if s.get("name") == name)


def test_digest_workflow_runs_the_whole_pipeline_in_order() -> None:
    runs = [step.get("run", "") for step in _workflow()["jobs"]["digest"]["steps"]]
    commands = ["paperpulse ingest", "dbt build", "paperpulse digest --out daily", "git push"]
    places = [next(i for i, run in enumerate(runs) if c in run) for c in commands]
    assert places == sorted(places)


def test_digest_workflow_can_push() -> None:
    """The default token is read-only, so every push used to be refused (403)."""
    assert _workflow()["permissions"]["contents"] == "write"


def test_digest_workflow_does_not_swallow_failures() -> None:
    """`|| true` once kept this job green for weeks while it saved nothing."""
    script = _step("Commit digest")
    assert "|| true" not in script
    assert "|| echo" not in script


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("filename", ["2026-01-02.md", "shown.json"])
def test_digest_archive_is_not_gitignored(filename: str) -> None:
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", f"daily/{filename}"],
        cwd=ROOT,
    )
    if result.returncode == 128:
        pytest.skip("not a git checkout")
    assert result.returncode == 1, "archive path is gitignored, so it would never be committed"
