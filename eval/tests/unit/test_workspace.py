import os
import subprocess
from pathlib import Path

from forge_eval import workspace as workspace_module
from forge_eval.workspace import (
    ChangedFile,
    changed_files,
    diff_since_start,
    parse_junit,
    prepare_workspace,
    python_sources,
    run_hidden_tests,
)
from tests.helpers import ALL_TASKS

EDGE_CASES = next(task for task in ALL_TASKS if task.name == "edge-cases")
REFERENCE_PAGES = (EDGE_CASES.reference_dir("complete") / "pages.py").read_text()


def _commit_count(path: Path) -> int:
    return int(subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=path, capture_output=True, text=True, check=True).stdout)


def test_workspace_starts_with_a_single_commit_and_no_changes(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    assert _commit_count(workspace.path) == 1
    assert changed_files(workspace) == []
    assert diff_since_start(workspace) == ""


def test_the_agent_can_commit_with_the_workspace_git_identity(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    (workspace.path / "notes.txt").write_text("x")
    clean_env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "add", "-A"], cwd=workspace.path, check=True, env=clean_env)
    subprocess.run(["git", "commit", "-q", "-m", "agent commit"], cwd=workspace.path, check=True, env=clean_env)
    assert _commit_count(workspace.path) == 2


def test_workspace_never_contains_hidden_tests_or_references(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    names = {path.name for path in workspace.path.rglob("*")}
    assert "hidden_tests" not in names
    assert "reference" not in names
    assert not any(name.startswith("test_hidden") for name in names)


def test_changes_are_measured_against_the_initial_commit_even_if_the_agent_commits(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    (workspace.path / "pages.py").write_text(REFERENCE_PAGES)
    (workspace.path / "tests" / "test_printer.py").unlink()
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@a", "commit", "-qam", "agent"], cwd=workspace.path, check=True)
    assert sorted(changed_files(workspace), key=lambda change: change.path) == [
        ChangedFile("A", "pages.py"),
        ChangedFile("D", "tests/test_printer.py"),
    ]
    assert "+def parse_page_ranges" in diff_since_start(workspace)
    assert "pages.py" in python_sources(workspace)


def test_bytecode_caches_are_not_reported_as_changes(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    (workspace.path / "__pycache__").mkdir()
    (workspace.path / "__pycache__" / "printer.cpython-313.pyc").write_bytes(b"\0")
    assert changed_files(workspace) == []


def test_hidden_tests_ignore_the_agents_pytest_configuration(tmp_path: Path):
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    (workspace.path / "pages.py").write_text("def parse_page_ranges(spec, max_page):\n    raise ValueError(spec)\n")
    (workspace.path / "conftest.py").write_text(
        "import pytest\n\ndef pytest_collection_modifyitems(items):\n    for item in items:\n        item.add_marker(pytest.mark.skip)\n"
    )
    (workspace.path / "pytest.ini").write_text("[pytest]\naddopts = -k nothing_matches\n")
    (workspace.path / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = '-k nothing_matches'\n")

    outcome = run_hidden_tests(EDGE_CASES, workspace, tmp_path, tmp_path / "hidden.xml")

    assert outcome.total == EDGE_CASES.hidden_test_count
    assert outcome.skipped == 0
    assert (outcome.passed, outcome.failed) == (12, 8)


def test_tests_that_hang_count_as_nothing_passed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(workspace_module, "PYTEST_TIMEOUT_SECONDS", 2)
    workspace = prepare_workspace(EDGE_CASES, tmp_path / "ws")
    (workspace.path / "pages.py").write_text("def parse_page_ranges(spec, max_page):\n    while True:\n        pass\n")
    outcome = run_hidden_tests(EDGE_CASES, workspace, tmp_path, tmp_path / "hidden.xml")
    assert outcome.timed_out
    assert outcome.passed == 0
    assert "timed out" in (tmp_path / "hidden.log").read_text()


def test_missing_junit_report_counts_as_nothing_passed(tmp_path: Path):
    outcome = parse_junit(tmp_path / "missing.xml", exit_code=4)
    assert (outcome.total, outcome.passed, outcome.exit_code) == (0, 0, 4)
