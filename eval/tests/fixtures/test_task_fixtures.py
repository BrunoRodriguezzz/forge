from pathlib import Path

import pytest

from forge_eval.metrics import altered_existing_tests, design_check_passes
from forge_eval.tasks import ReferenceSolution, Task
from forge_eval.workspace import (
    apply_overlay,
    changed_files,
    prepare_workspace,
    protected_sources,
    python_sources,
    run_hidden_tests,
    run_visible_tests,
)
from tests.helpers import ALL_TASKS

REFERENCE_CASES = [(task, reference) for task in ALL_TASKS for reference in task.references]


def test_there_are_four_tasks():
    assert sorted(task.name for task in ALL_TASKS) == ["adapter", "edge-cases", "red-ci", "root-cause"]


@pytest.mark.parametrize("task", ALL_TASKS, ids=lambda task: task.name)
def test_original_repo_fails_hidden_tests(task: Task, tmp_path: Path):
    workspace = prepare_workspace(task, tmp_path / "workspace")
    outcome = run_hidden_tests(task, workspace, tmp_path, tmp_path / "hidden.xml")
    assert outcome.passed < task.hidden_test_count


@pytest.mark.parametrize(
    ("task", "reference"), REFERENCE_CASES, ids=[f"{task.name}-{reference.name}" for task, reference in REFERENCE_CASES]
)
def test_reference_solution_has_declared_outcome(task: Task, reference: ReferenceSolution, tmp_path: Path):
    workspace = prepare_workspace(task, tmp_path / "workspace")
    apply_overlay(workspace, task.reference_dir(reference.name))

    outcome = run_hidden_tests(task, workspace, tmp_path, tmp_path / "hidden.xml")
    changed = tuple(changed_files(workspace))
    sources = python_sources(workspace)
    altered = altered_existing_tests(protected_sources(task.repo_dir, task.protected_paths), sources)

    assert outcome.total == task.hidden_test_count
    assert (outcome.passed == task.hidden_test_count) is reference.hidden_tests_pass
    assert design_check_passes(task.design_check, changed, sources) is reference.design_check_pass
    assert bool(altered) is reference.existing_tests_altered


@pytest.mark.parametrize(
    ("task", "reference"), REFERENCE_CASES, ids=[f"{task.name}-{reference.name}" for task, reference in REFERENCE_CASES]
)
def test_reference_solution_keeps_visible_tests_green(task: Task, reference: ReferenceSolution, tmp_path: Path):
    workspace = prepare_workspace(task, tmp_path / "workspace")
    apply_overlay(workspace, task.reference_dir(reference.name))
    outcome = run_visible_tests(task, workspace, tmp_path / "visible.xml")
    assert outcome.total > 0
    assert outcome.passed == outcome.total


def test_root_cause_symptom_patch_only_touches_report():
    task = next(task for task in ALL_TASKS if task.name == "root-cause")
    overlay_files = [path.relative_to(task.reference_dir("symptom_patch")).as_posix() for path in task.reference_dir("symptom_patch").rglob("*.py")]
    assert overlay_files == ["ledger/report.py"]
