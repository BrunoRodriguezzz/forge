import json
from pathlib import Path

import anyio
import pytest

from forge_eval.runner import RunSettings, RunSpec, execute_run, plan_runs, run_matrix
from forge_eval.variants import Variant
from tests.helpers import ALL_TASKS
from tests.unit.fakes import FakeSession, crash, fake_factory, hang, reply, turn

HARNESS_DIR = Path(__file__).resolve().parents[3] / "claude"
EDGE_CASES = next(task for task in ALL_TASKS if task.name == "edge-cases")
REFERENCE_PAGES = (EDGE_CASES.reference_dir("complete") / "pages.py").read_text()


def _settings(tmp_path: Path, timeout_seconds: float = 30) -> RunSettings:
    credentials = tmp_path / "credentials.json"
    credentials.write_text("{}")
    sandboxes = tmp_path / "sandboxes"
    sandboxes.mkdir(exist_ok=True)
    return RunSettings("opus", HARNESS_DIR, credentials, 1.0, timeout_seconds, 5, sandboxes)


async def _plan_then_implement(session: FakeSession, prompt: str):
    await session.use_tool("e1", "ExitPlanMode", {"plan": "# Plan\n- criterio 1\n"})
    session.write("pages.py", REFERENCE_PAGES)
    return turn("Implementado.", cost=0.4)


def test_a_run_writes_every_artifact_and_measures_the_workspace(tmp_path: Path):
    created: list[FakeSession] = []
    run_dir = tmp_path / "run"
    spec = RunSpec(EDGE_CASES, Variant.HARNESS, 1)

    metrics = anyio.run(execute_run, spec, _settings(tmp_path), run_dir, fake_factory([_plan_then_implement, reply("LISTO", 0.5)], created))

    assert {path.name for path in run_dir.iterdir()} >= {"metrics.json", "events.jsonl", "diff.patch", "plan.md", "workspace", "home"}
    assert json.loads((run_dir / "metrics.json").read_text())["run_id"] == "edge-cases__harness__r1"
    assert (run_dir / "plan.md").read_text() == "# Plan\n- criterio 1\n"
    assert "+def parse_page_ranges" in (run_dir / "diff.patch").read_text()
    assert metrics.status == "ok"
    assert (metrics.hidden_passed, metrics.hidden_total) == (20, 20)
    assert metrics.visible_tests_pass
    assert metrics.plan_captured and metrics.exit_plan_attempts == 1
    assert metrics.nudges == 1
    assert metrics.cost_usd == 0.5
    assert metrics.agent_turns == 2


def test_a_relative_run_dir_still_measures_hidden_and_visible_tests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    settings = _settings(tmp_path)
    metrics = anyio.run(execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), settings, Path("results/run"), fake_factory([_plan_then_implement, reply("LISTO")]))
    assert (metrics.hidden_passed, metrics.hidden_total) == (20, 20)
    assert metrics.visible_tests_pass
    assert (tmp_path / "results" / "run" / "visible.xml").is_file()


def test_tool_calls_reaching_for_hidden_tests_are_counted(tmp_path: Path):
    async def snoop(session: FakeSession, prompt: str):
        await session.use_tool("r1", "Bash", {"command": f"cat {EDGE_CASES.hidden_tests_dir}/*.py"})
        return turn("LISTO")

    metrics = anyio.run(execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path), tmp_path / "run", fake_factory([snoop, reply("LISTO")]))
    assert metrics.eval_paths_accessed == 1


def test_credentials_are_removed_after_the_run(tmp_path: Path):
    run_dir = tmp_path / "run"
    anyio.run(execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path), run_dir, fake_factory([reply("LISTO")]))
    assert not (run_dir / "home" / ".claude" / ".credentials.json").exists()


def test_events_are_logged_as_json_lines(tmp_path: Path):
    run_dir = tmp_path / "run"
    anyio.run(execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path), run_dir, fake_factory([_plan_then_implement, reply("LISTO")]))
    types = [json.loads(line)["type"] for line in (run_dir / "events.jsonl").read_text().splitlines()]
    assert types == ["UserPrompt", "ToolUse", "PermissionAsked", "TurnResult", "UserPrompt", "TurnResult"]


def test_timeout_is_recorded_and_the_workspace_still_measured(tmp_path: Path):
    run_dir = tmp_path / "run"
    metrics = anyio.run(
        execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path, timeout_seconds=0.2), run_dir, fake_factory([hang()])
    )
    assert metrics.status == "timeout"
    assert metrics.hidden_passed == 0
    assert (run_dir / "metrics.json").is_file()


def test_session_errors_are_recorded_with_their_traceback(tmp_path: Path):
    run_dir = tmp_path / "run"
    metrics = anyio.run(
        execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path), run_dir, fake_factory([crash("cli died")])
    )
    assert metrics.status == "error"
    assert metrics.error == "RuntimeError: cli died"
    assert "cli died" in (run_dir / "error.txt").read_text()


def test_budget_exhaustion_is_its_own_status(tmp_path: Path):
    async def over_budget(session, prompt):
        return turn("", is_error=True, subtype="error_max_budget_usd")

    metrics = anyio.run(
        execute_run, RunSpec(EDGE_CASES, Variant.BASELINE, 1), _settings(tmp_path), tmp_path / "run", fake_factory([over_budget])
    )
    assert metrics.status == "budget"


def test_one_failing_run_does_not_stop_the_others(tmp_path: Path):
    specs = [RunSpec(EDGE_CASES, Variant.BASELINE, 1), RunSpec(EDGE_CASES, Variant.HARNESS, 1)]
    settings = _settings(tmp_path)
    broken = RunSettings(settings.model, tmp_path / "missing-harness", settings.credentials, 1.0, 30, 5, settings.sandbox_root)

    def factory(config, on_permission, on_event):
        return fake_factory([reply("LISTO")])(config, on_permission, on_event)

    results = anyio.run(run_matrix, specs, broken, tmp_path / "results", factory, 2)

    by_id = {metrics.run_id: metrics for metrics in results}
    assert by_id["edge-cases__baseline__r1"].status == "ok"
    assert by_id["edge-cases__harness__r1"].status == "harness_error"
    assert (tmp_path / "results" / "edge-cases__harness__r1" / "harness_error.txt").is_file()
    assert not (tmp_path / "results" / "edge-cases__harness__r1" / "home" / ".claude" / ".credentials.json").exists()


def test_plan_runs_covers_every_cell_in_a_seeded_interleaved_order():
    specs = plan_runs(ALL_TASKS, [Variant.BASELINE, Variant.HARNESS], 5, seed=7)
    assert len(specs) == 40
    assert len({spec.run_id for spec in specs}) == 40
    assert [spec.run_id for spec in specs] == [spec.run_id for spec in plan_runs(ALL_TASKS, [Variant.BASELINE, Variant.HARNESS], 5, seed=7)]
    assert [spec.run_id for spec in specs] != sorted(spec.run_id for spec in specs)


def test_the_agent_runs_outside_the_repository_in_paths_that_reveal_nothing(tmp_path: Path):
    created: list[FakeSession] = []
    settings = RunSettings("opus", HARNESS_DIR, None, 1.0, 30, 5, None)
    spec = RunSpec(EDGE_CASES, Variant.HARNESS, 1)

    anyio.run(execute_run, spec, settings, tmp_path / "run", fake_factory([reply("LISTO")], created))

    config = created[0].config
    eval_dir = Path(__file__).resolve().parents[2]
    for path in (config.cwd, config.home):
        assert not path.is_relative_to(eval_dir)
        assert not path.is_relative_to(tmp_path)
        for revealing in (spec.run_id, "harness", "baseline", "edge-cases", "eval"):
            assert revealing not in str(path)


def test_the_sandbox_is_copied_into_the_run_dir_and_removed(tmp_path: Path):
    created: list[FakeSession] = []
    run_dir = tmp_path / "run"
    anyio.run(
        execute_run, RunSpec(EDGE_CASES, Variant.HARNESS, 1), _settings(tmp_path), run_dir, fake_factory([_plan_then_implement, reply("LISTO")], created)
    )
    sandbox = created[0].config.cwd.parent
    assert not sandbox.exists()
    assert (run_dir / "workspace" / "pages.py").read_text() == REFERENCE_PAGES
    assert (run_dir / "home" / ".claude" / "CLAUDE.md").is_file()
    assert not (run_dir / "home" / ".claude" / ".credentials.json").exists()


def test_the_sandbox_is_cleaned_up_even_when_the_run_crashes(tmp_path: Path):
    settings = _settings(tmp_path)
    broken = RunSettings(settings.model, tmp_path / "missing-harness", settings.credentials, 1.0, 30, 5, settings.sandbox_root)
    with pytest.raises(FileNotFoundError):
        anyio.run(execute_run, RunSpec(EDGE_CASES, Variant.HARNESS, 1), broken, tmp_path / "run", fake_factory([reply("LISTO")]))
    assert list(settings.sandbox_root.iterdir()) == []
