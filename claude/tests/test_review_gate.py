"""Runs hooks/review-gate.sh the way Claude Code does: one process per hook event, JSON on stdin. Requires jq."""

import json
import os
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "review-gate.sh"


class Gate:
    def __init__(self, tmp_path: Path):
        self.home = tmp_path / "home"
        self.project = tmp_path / "project"
        self.home.mkdir()
        self.project.mkdir()

    def hook(self, mode: str, **event) -> dict:
        payload = {"session_id": "s1", "cwd": str(self.project), **event}
        env = {**os.environ, "HOME": str(self.home), "CLAUDE_PROJECT_DIR": str(self.project)}
        result = subprocess.run(["bash", str(HOOK), mode], input=json.dumps(payload), capture_output=True, text=True, env=env, check=True)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def edit(self, old: str, new: str) -> None:
        self.hook("post-edit", tool_input={"file_path": str(self.project / "app.py"), "old_string": old, "new_string": new})

    def write(self, content: str) -> None:
        self.hook("post-edit", tool_input={"file_path": str(self.project / "app.py"), "content": content})

    def code_review(self) -> None:
        self.hook("subagent-stop", agent_type="code-reviewer")

    def stop(self) -> dict:
        return self.hook("stop", stop_hook_active=False)


@pytest.fixture
def gate(tmp_path: Path) -> Gate:
    return Gate(tmp_path)


def lines(count: int) -> str:
    return "\n".join(f"line {n}" for n in range(count))


def test_a_large_change_needs_a_review(gate: Gate):
    gate.write(lines(11))
    assert gate.stop()["decision"] == "block"


def test_a_small_change_is_not_reviewed_and_the_user_is_told(gate: Gate):
    gate.edit(lines(2), lines(3))
    assert gate.stop() == {"systemMessage": "review-gate: 3 changed lines were not reviewed by code-reviewer (threshold: 10)."}


def test_small_changes_after_a_review_add_up_until_they_need_a_new_one(gate: Gate):
    gate.write(lines(40))
    gate.code_review()
    gate.edit("a", lines(6))
    assert "decision" not in gate.stop()
    gate.edit(lines(5), "b")
    assert gate.stop()["decision"] == "block"


def test_a_multi_edit_counts_every_edit(gate: Gate):
    gate.write(lines(40))
    gate.code_review()
    edits = [{"old_string": lines(4), "new_string": lines(6)}, {"old_string": lines(5), "new_string": "x"}]
    gate.hook("post-edit", tool_input={"file_path": str(gate.project / "app.py"), "edits": edits})
    assert gate.stop()["decision"] == "block"


def test_a_review_clears_the_pending_lines(gate: Gate):
    gate.write(lines(40))
    gate.code_review()
    gate.edit("a", lines(30))
    gate.code_review()
    assert gate.stop() == {}


def test_edits_outside_the_project_need_no_review(gate: Gate, tmp_path: Path):
    gate.hook("post-edit", tool_input={"file_path": str(tmp_path / "notes.md"), "content": "x"})
    assert gate.stop() == {}


def test_plan_needs_a_review_before_exiting_plan_mode(gate: Gate):
    denied = gate.hook("exit-plan", tool_input={"planFilePath": "/plans/p.md"})
    assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
    gate.hook("subagent-stop", agent_type="plan-reviewer")
    assert gate.hook("exit-plan", tool_input={"planFilePath": "/plans/p.md"}) == {}


def test_the_stop_is_blocked_again_for_edits_made_after_another_hook_blocked(gate: Gate):
    gate.write(lines(40))
    assert gate.hook("stop", stop_hook_active=True)["decision"] == "block"


def test_the_stop_gives_up_after_three_blocks_and_tells_the_user(gate: Gate):
    gate.write(lines(40))
    for _ in range(3):
        assert gate.hook("stop", stop_hook_active=True)["decision"] == "block"
    assert gate.hook("stop", stop_hook_active=True) == {
        "systemMessage": "review-gate: code-reviewer did not run after 3 requests; 40 changed lines are unreviewed."
    }


def test_a_new_turn_starts_the_block_count_again(gate: Gate):
    gate.write(lines(40))
    for _ in range(4):
        gate.hook("stop", stop_hook_active=True)
    assert gate.stop()["decision"] == "block"


def git(project: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=project, check=True, capture_output=True)


@pytest.fixture
def repo(gate: Gate) -> Gate:
    (gate.project / "app.py").write_text(lines(40) + "\n")
    git(gate.project, "init", "-q")
    git(gate.project, "add", "-A")
    git(gate.project, "commit", "-qm", "init")
    return gate


def run_bash(gate: Gate, command, tool_use_id: str = "toolu_1") -> None:
    gate.hook("pre-bash", tool_use_id=tool_use_id)
    command()
    gate.hook("post-bash", tool_use_id=tool_use_id)


def test_lines_a_bash_command_changes_need_a_review(repo: Gate):
    run_bash(repo, lambda: (repo.project / "app.py").write_text(lines(40) + "\n" + lines(20) + "\n"))
    assert repo.stop()["decision"] == "block"


def test_a_file_a_bash_command_creates_counts_all_its_lines(repo: Gate):
    run_bash(repo, lambda: (repo.project / "new.py").write_text(lines(3) + "\n"))
    assert repo.stop() == {"systemMessage": "review-gate: 3 changed lines were not reviewed by code-reviewer (threshold: 10)."}


def test_a_bash_command_that_rewrites_lines_counts_them_once(repo: Gate):
    rewritten = "\n".join(f"line {n}" if n >= 4 else f"changed {n}" for n in range(40)) + "\n"
    run_bash(repo, lambda: (repo.project / "app.py").write_text(rewritten))
    assert repo.stop()["systemMessage"].startswith("review-gate: 4 changed lines")


def test_committing_in_a_bash_command_is_not_a_change(repo: Gate):
    (repo.project / "app.py").write_text(lines(60) + "\n")
    run_bash(repo, lambda: git(repo.project, "commit", "-qam", "more"))
    assert repo.stop() == {}


def test_a_bash_command_that_only_reads_needs_no_review(repo: Gate):
    (repo.project / "app.py").write_text(lines(60) + "\n")
    run_bash(repo, lambda: (repo.project / "app.py").read_text())
    assert repo.stop() == {}


def test_bash_commands_outside_a_git_repository_are_not_tracked(gate: Gate):
    run_bash(gate, lambda: (gate.project / "app.py").write_text(lines(40)))
    assert gate.stop() == {}


def test_a_bash_command_that_ends_without_post_bash_is_counted_at_the_stop(repo: Gate):
    repo.hook("pre-bash", tool_use_id="toolu_failed")
    (repo.project / "app.py").write_text(lines(40) + "\n" + lines(20) + "\n")
    assert repo.stop()["decision"] == "block"
