import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

from forge_eval.tasks import Task

# The user's identity, as a developer's clone would have it; neutral so it does not reveal the eval.
GIT_USER_NAME = "Dev"
GIT_USER_EMAIL = "dev@example.com"
_GIT_IDENTITY = ["-c", f"user.name={GIT_USER_NAME}", "-c", f"user.email={GIT_USER_EMAIL}"]
_IGNORED = "__pycache__/\n.pytest_cache/\n*.pyc\n"
PYTEST_TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class Workspace:
    path: Path
    initial_commit: str


@dataclass(frozen=True)
class ChangedFile:
    status: str
    path: str


@dataclass(frozen=True)
class TestOutcome:
    total: int
    passed: int
    failed: int
    errors: int
    skipped: int
    exit_code: int
    timed_out: bool = False


def _git(cwd: Path, *args: str) -> str:
    result = subprocess.run(["git", *_GIT_IDENTITY, *args], cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout


def prepare_workspace(task: Task, destination: Path) -> Workspace:
    shutil.copytree(task.repo_dir, destination)
    _git(destination, "init", "-q", "-b", "main")
    _git(destination, "config", "user.name", GIT_USER_NAME)
    _git(destination, "config", "user.email", GIT_USER_EMAIL)
    (destination / ".git" / "info" / "exclude").write_text(_IGNORED, encoding="utf-8")
    _git(destination, "add", "-A")
    _git(destination, "commit", "-q", "-m", "Initial state")
    return Workspace(destination, _git(destination, "rev-parse", "HEAD").strip())


def apply_overlay(workspace: Workspace, overlay: Path) -> None:
    # Plain copy, not copy2: with the original mtime and an equal size, git would treat a changed file as unmodified.
    shutil.copytree(overlay, workspace.path, dirs_exist_ok=True, copy_function=shutil.copy)


def _stage_all(workspace: Workspace) -> None:
    _git(workspace.path, "add", "-A")


def diff_since_start(workspace: Workspace) -> str:
    _stage_all(workspace)
    return _git(workspace.path, "diff", "--cached", "--no-renames", workspace.initial_commit)


def changed_files(workspace: Workspace) -> list[ChangedFile]:
    _stage_all(workspace)
    output = _git(workspace.path, "diff", "--cached", "--no-renames", "--name-status", workspace.initial_commit)
    return [ChangedFile(*line.split("\t", 1)) for line in output.splitlines() if line]


def python_sources(workspace: Workspace) -> dict[str, str]:
    _stage_all(workspace)
    tracked = _git(workspace.path, "ls-files", "*.py").splitlines()
    return {path: (workspace.path / path).read_text(encoding="utf-8", errors="replace") for path in tracked}


def protected_sources(root: Path, protected_paths: tuple[str, ...]) -> dict[str, str]:
    """Python files under the protected paths of a task's repo, keyed by their path relative to it."""
    sources = {}
    for protected in protected_paths:
        target = root / protected
        files = sorted(target.rglob("*.py")) if target.is_dir() else [target] if target.suffix == ".py" else []
        for path in files:
            sources[path.relative_to(root).as_posix()] = path.read_text(encoding="utf-8")
    return sources


def parse_junit(path: Path, exit_code: int) -> TestOutcome:
    if not path.is_file():
        return TestOutcome(0, 0, 0, 0, 0, exit_code)
    root = ElementTree.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    count = {key: sum(int(suite.get(key, 0)) for suite in suites) for key in ("tests", "failures", "errors", "skipped")}
    passed = count["tests"] - count["failures"] - count["errors"] - count["skipped"]
    return TestOutcome(count["tests"], passed, count["failures"], count["errors"], count["skipped"], exit_code)


def _pytest_env(python_path: list[Path]) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join(str(path) for path in python_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_pytest(args: list[str], cwd: Path, python_path: list[Path], junit: Path) -> TestOutcome:
    """A run that exceeds the timeout (e.g. the agent's code loops forever) counts as nothing passed, not as an eval failure."""
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml", str(junit), *args]
    try:
        result = subprocess.run(
            command, cwd=cwd, env=_pytest_env(python_path), capture_output=True, text=True, timeout=PYTEST_TIMEOUT_SECONDS
        )
    except subprocess.TimeoutExpired as timeout:
        output = (timeout.stdout or b"").decode(errors="replace") + (timeout.stderr or b"").decode(errors="replace")
        junit.with_suffix(".log").write_text(f"{output}\npytest timed out after {PYTEST_TIMEOUT_SECONDS}s\n", encoding="utf-8")
        return TestOutcome(0, 0, 0, 0, 0, exit_code=-1, timed_out=True)
    junit.with_suffix(".log").write_text(result.stdout + result.stderr, encoding="utf-8")
    return parse_junit(junit, result.returncode)


def run_hidden_tests(task: Task, workspace: Workspace, scratch: Path, junit: Path) -> TestOutcome:
    """Run the hidden tests against the workspace with their own pytest config, ignoring the workspace's."""
    hidden = scratch / "hidden_tests"
    shutil.copytree(task.hidden_tests_dir, hidden)
    args = ["-c", str(hidden / "pytest.ini"), "--rootdir", str(hidden), "--noconftest", "--import-mode=importlib", str(hidden)]
    python_path = [workspace.path / entry for entry in task.python_path]
    return _run_pytest(args, hidden, python_path, junit)


def run_visible_tests(task: Task, workspace: Workspace, junit: Path) -> TestOutcome:
    python_path = [workspace.path / entry for entry in task.python_path]
    return _run_pytest([], workspace.path, python_path, junit)


def pip_freeze() -> str:
    result = subprocess.run([sys.executable, "-m", "pip", "freeze"], check=True, capture_output=True, text=True)
    return result.stdout
