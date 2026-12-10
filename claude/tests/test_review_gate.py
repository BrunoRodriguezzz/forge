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


def test_the_first_review_is_required_however_small_the_change(gate: Gate):
    gate.edit("a", "b")
    assert gate.stop()["decision"] == "block"


def test_a_small_change_after_a_review_is_not_reviewed_again_and_the_user_is_told(gate: Gate):
    gate.write(lines(40))
    gate.code_review()
    gate.edit(lines(2), lines(3))
    assert gate.stop() == {
        "systemMessage": "review-gate: 3 changed lines since the last code review were not reviewed again (threshold: 10)."
    }


def test_small_changes_add_up_until_they_need_a_review(gate: Gate):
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
