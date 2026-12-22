"""Regression coverage for the scheduled digest workflow.

Only reads tracked files. An earlier version read `paperpulse.yaml`, which is
gitignored (.gitignore) -- so it passed on the author's machine and failed in
CI with FileNotFoundError. The scheduled run writes its own minimal one, which
only sets where the digest archive lives; everything else is a config default.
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


def test_digest_workflow_installs_the_semantic_extra() -> None:
    """The daily digest wants real embeddings, so its install must pull the
    optional `semantic` extra -- guard against someone dropping it and silently
    downgrading the scheduled digest to the hashing fallback."""
    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "digest.yml").read_text(encoding="utf-8")
    )
    runs = " ".join(
        step["run"] for step in workflow["jobs"]["digest"]["steps"] if "run" in step
    )
    assert ".[semantic]" in runs


def test_digest_workflow_can_push() -> None:
    """The default token is read-only, so every push used to be refused (403)."""
    assert _workflow()["permissions"]["contents"] == "write"


def test_digest_workflow_does_not_swallow_failures() -> None:
    """`|| true` once kept this job green for weeks while it saved nothing."""
    script = _step("Commit digest")
    assert "|| true" not in script
    assert "|| echo" not in script


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("filename", ["2026-01-02.md", "state.json"])
def test_digest_archive_is_not_gitignored(filename: str) -> None:
    config = yaml.safe_load(_step("Configure archive location").split("'")[1].replace("\\n", "\n"))
    assert config == {"output_dir": "daily", "state_path": "daily/state.json"}
    result = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", f"{config['output_dir']}/{filename}"],
        cwd=ROOT,
    )
    if result.returncode == 128:
        pytest.skip("not a git checkout")
    assert result.returncode == 1, "archive path is gitignored, so it would never be committed"
