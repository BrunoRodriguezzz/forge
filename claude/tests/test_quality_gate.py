"""Runs hooks/quality-gate.py the way Claude Code does: one process per hook event, JSON on stdin.

Requires semgrep and ruff on PATH.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "quality-gate.py"

SILENCED = """\
def legacy():
    try:
        work()
    except ValueError:
        pass
"""


class Harness:
    def __init__(self, tmp_path: Path, path_env: str | None = None):
        self.home = tmp_path / "home"
        self.project = tmp_path / "project"
        self.home.mkdir()
        self.project.mkdir()
        self.path_env = path_env or os.environ["PATH"]

    def hook(self, mode: str, file: Path | None = None, stop_hook_active: bool = False, **extra) -> dict:
        event = {"session_id": "s1", "cwd": str(self.project), "stop_hook_active": stop_hook_active, **extra}
        if file is not None:
            event["tool_input"] = {"file_path": str(file)}
        env = {"HOME": str(self.home), "CLAUDE_PROJECT_DIR": str(self.project), "PATH": self.path_env}
        result = subprocess.run(
            [sys.executable, str(HOOK), mode], input=json.dumps(event), capture_output=True, text=True, env=env, check=True
        )
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def edit(self, rel: str, content: str) -> dict:
        path = self.project / rel
        self.hook("pre-edit", path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return self.hook("post-edit", path)

    def write(self, rel: str, content: str) -> None:
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def reported_lines(output: dict) -> list[str]:
    return [line for line in output.get("reason", "").splitlines() if line.startswith("- ")]


def test_existing_findings_do_not_block_an_edit(harness: Harness):
    harness.write("app.py", SILENCED)
    assert harness.edit("app.py", SILENCED + "\n\ndef other():\n    return 1\n") == {}


def test_reports_the_finding_the_edit_introduced_at_its_line(harness: Harness):
    harness.write("app.py", SILENCED)
    added = "def new():\n    try:\n        work()\n    except KeyError:\n        pass\n\n\n"
    output = harness.edit("app.py", added + SILENCED)
    assert output["decision"] == "block"
    assert reported_lines(output) == [
        "- app.py:2 [semgrep/silenced-error] The error is silenced: the except block does nothing. "
        "Handle it or let it propagate; if it cannot happen, don't catch it."
    ]


def test_moving_existing_code_is_not_a_new_finding(harness: Harness):
    harness.write("app.py", "def first():\n    return 1\n\n\n" + SILENCED)
    assert harness.edit("app.py", SILENCED + "\n\ndef first():\n    return 1\n") == {}


def test_every_finding_in_a_new_file_is_new(harness: Harness):
    output = harness.edit("tests/test_new.py", "import pytest\n\n\n@pytest.mark.skip\ndef test_a():\n    assert True\n")
    assert [line.split(" ")[1] for line in reported_lines(output)] == ["tests/test_new.py:4"]


def test_a_shortcut_must_name_its_limit_and_when_to_upgrade(harness: Harness):
    harness.write("app.py", "")
    code = "CACHE = {}  # shortcut: in-memory, move to redis past one worker\nRETRIES = 0  # shortcut: no retries\n"
    output = harness.edit("app.py", code)
    assert [line.split(" ")[1:3] for line in reported_lines(output)] == [["app.py:2", "[semgrep/shortcut-without-limit]"]]


def test_ruff_runs_only_when_the_project_configures_it(harness: Harness):
    harness.write("legacy.py", "")
    assert harness.edit("legacy.py", "import sys\n") == {}
    harness.write("app.py", "import sys\n")
    harness.write("pyproject.toml", '[tool.ruff.lint]\nselect = ["F401"]\n')
    output = harness.edit("app.py", "import os\nimport sys\n")
    assert reported_lines(output) == ["- app.py:1 [ruff/F401] `os` imported but unused"]


def test_project_semgrep_rules_apply_with_their_path_filters(harness: Harness):
    harness.write(
        ".semgrep/architecture.yml",
        """\
rules:
  - id: sdk-only-in-adapter
    message: Only notifications.py talks to smsgateway; use the adapter.
    severity: ERROR
    languages: [python]
    paths:
      exclude: ["/notifications.py"]
    pattern-either:
      - pattern: import smsgateway
      - pattern: from smsgateway import $X
""",
    )
    assert harness.edit("notifications.py", "import smsgateway\n") == {}
    output = harness.edit("inventory.py", "from smsgateway import Client\n")
    assert reported_lines(output) == [
        "- inventory.py:1 [semgrep/sdk-only-in-adapter] Only notifications.py talks to smsgateway; use the adapter."
    ]


def test_files_outside_the_project_are_ignored(harness: Harness, tmp_path: Path):
    outside = tmp_path / "outside.py"
    harness.hook("pre-edit", outside)
    outside.write_text(SILENCED)
    assert harness.hook("post-edit", outside) == {}
    assert harness.hook("stop") == {}


def test_stop_blocks_until_fixed_and_gives_up_after_three_attempts(harness: Harness):
    harness.edit("app.py", SILENCED)
    for attempt in range(3):
        assert harness.hook("stop", stop_hook_active=attempt > 0)["decision"] == "block"
    gave_up = harness.hook("stop", stop_hook_active=True)
    assert "decision" not in gave_up
    assert "still failing after 3 attempts" in gave_up["systemMessage"]
    assert harness.hook("stop")["decision"] == "block", "a new turn starts counting again"
    harness.write("app.py", "def legacy():\n    work()\n")
    assert harness.hook("stop", stop_hook_active=True) == {}


def test_missing_semgrep_is_reported_to_the_user_once(tmp_path: Path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    harness = Harness(tmp_path, path_env=str(bin_dir))
    assert harness.edit("app.py", SILENCED) == {}
    assert harness.hook("stop") == {"systemMessage": "quality-gate: semgrep is not installed: the semgrep rules were not checked"}
    assert harness.hook("stop") == {}


def declare_tests(harness: Harness, command: str) -> None:
    harness.write(".forge.toml", f"[checks]\ntests = {command!r}\n")


def test_failing_project_tests_block_finishing_until_they_pass(harness: Harness):
    declare_tests(harness, "grep -q fixed app.py || { echo 'expected fixed'; exit 1; }")
    harness.edit("app.py", "broken\n")
    output = harness.hook("stop")
    assert output["decision"] == "block"
    assert "`grep -q fixed app.py || { echo 'expected fixed'; exit 1; }` failed (exit code 1)" in output["reason"]
    assert "expected fixed" in output["reason"]
    harness.write("app.py", "fixed\n")
    assert harness.hook("stop", stop_hook_active=True) == {}


def test_project_tests_do_not_run_again_while_the_files_are_unchanged(harness: Harness):
    declare_tests(harness, "echo run >> runs.log")
    harness.edit("app.py", "x = 1\n")
    assert harness.hook("stop") == {}
    assert harness.hook("stop") == {}
    assert (harness.project / "runs.log").read_text() == "run\n"
    harness.edit("app.py", "x = 2\n")
    assert harness.hook("stop") == {}
    assert (harness.project / "runs.log").read_text() == "run\nrun\n"


def test_project_tests_run_only_when_the_session_changed_code(harness: Harness):
    declare_tests(harness, "exit 1")
    assert harness.hook("stop") == {}


def test_an_invalid_project_config_is_reported_to_the_user(harness: Harness):
    harness.write(".forge.toml", "[checks\n")
    harness.edit("app.py", "x = 1\n")
    assert harness.hook("stop")["systemMessage"].startswith("quality-gate: .forge.toml is not valid TOML")


UNUSED_IMPORT = "import os\n\n\ndef main():\n    return 1\n"
CLEAN = "def main():\n    return 1\n"


def git(project: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=project, check=True, capture_output=True)


@pytest.fixture
def repo(harness: Harness) -> Harness:
    """A git project whose ruff config makes an unused import a finding, so these tests do not need semgrep."""
    harness.write("pyproject.toml", "[tool.ruff]\n")
    harness.write("app.py", CLEAN)
    git(harness.project, "init", "-q")
    git(harness.project, "add", "-A")
    git(harness.project, "commit", "-qm", "init")
    return harness


def run_bash(harness: Harness, command, tool_use_id: str = "toolu_1") -> dict:
    harness.hook("pre-bash", tool_use_id=tool_use_id)
    command()
    return harness.hook("post-bash", tool_use_id=tool_use_id)


def test_a_finding_a_bash_command_introduces_is_reported(repo: Harness):
    output = run_bash(repo, lambda: repo.write("app.py", UNUSED_IMPORT))
    assert output["decision"] == "block"
    assert reported_lines(output) == ["- app.py:1 [ruff/F401] `os` imported but unused"]


def test_a_finding_in_a_file_a_bash_command_creates_is_reported(repo: Harness):
    output = run_bash(repo, lambda: repo.write("pkg/new.py", UNUSED_IMPORT))
    assert reported_lines(output) == ["- pkg/new.py:1 [ruff/F401] `os` imported but unused"]


def test_findings_a_file_had_before_the_bash_command_are_not_new(repo: Harness):
    repo.write("app.py", UNUSED_IMPORT)
    assert run_bash(repo, lambda: repo.write("app.py", UNUSED_IMPORT + "\n\ndef other():\n    return 2\n")) == {}


def test_a_finding_a_bash_command_introduced_blocks_the_stop(repo: Harness):
    run_bash(repo, lambda: repo.write("app.py", UNUSED_IMPORT))
    assert repo.hook("stop")["decision"] == "block"


def test_files_a_bash_command_changes_run_the_project_tests(repo: Harness):
    repo.write(".forge.toml", '[checks]\ntests = "exit 3"\n')
    git(repo.project, "add", "-A")
    git(repo.project, "commit", "-qm", "tests")
    run_bash(repo, lambda: repo.write("app.py", CLEAN + "\n\ndef other():\n    return 2\n"))
    assert "exit code 3" in repo.hook("stop")["reason"]


def test_a_bash_command_that_changes_nothing_tracks_nothing(repo: Harness):
    repo.write(".forge.toml", '[checks]\ntests = "exit 3"\n')
    repo.write("app.py", UNUSED_IMPORT)
    run_bash(repo, lambda: (repo.project / "app.py").read_text())
    assert repo.hook("stop") == {}


def test_committing_in_a_bash_command_is_not_a_change(repo: Harness):
    repo.write(".forge.toml", '[checks]\ntests = "exit 3"\n')
    repo.write("app.py", UNUSED_IMPORT)
    run_bash(repo, lambda: git(repo.project, "commit", "-qam", "wip"))
    assert repo.hook("stop") == {}


def test_bash_commands_outside_a_git_repository_are_not_tracked(harness: Harness):
    harness.write("pyproject.toml", "[tool.ruff]\n")
    assert run_bash(harness, lambda: harness.write("app.py", UNUSED_IMPORT)) == {}


def test_a_bash_command_that_ends_without_post_bash_is_checked_at_the_stop(repo: Harness):
    repo.hook("pre-bash", tool_use_id="toolu_failed")
    repo.write("app.py", UNUSED_IMPORT)
    assert "F401" in repo.hook("stop")["reason"]
