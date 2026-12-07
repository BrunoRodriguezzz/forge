import anyio
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from forge_eval.events import (
    AssistantText,
    SessionInit,
    TaskFinished,
    TaskStarted,
    ToolResult,
    ToolUse,
    TurnResult,
    WakeUpWaitExpired,
)
from forge_eval.session import IdleTracker, translate, wait_until_idle


def _result(cost: float = 0.1) -> TurnResult:
    return TurnResult(False, "success", cost, "done", "completed", 1)


def test_translate_assistant_message_keeps_text_and_tool_uses_with_parent():
    message = AssistantMessage(
        content=[TextBlock("hola"), ToolUseBlock("t1", "ExitPlanMode", {"plan": "p"})], model="m", parent_tool_use_id="parent"
    )
    assert translate(message) == [AssistantText("hola", "parent"), ToolUse("t1", "ExitPlanMode", {"plan": "p"}, "parent")]


def test_translate_tool_results_flatten_text_content():
    message = UserMessage(content=[ToolResultBlock("t1", [{"type": "text", "text": "hook error"}], True)])
    assert translate(message) == [ToolResult("t1", True, "hook error", None)]
    from_subagent = UserMessage(content=[ToolResultBlock("t2", "ok", False)], parent_tool_use_id="agent")
    assert translate(from_subagent) == [ToolResult("t2", False, "ok", "agent")]


def test_translate_task_lifecycle():
    started = TaskStartedMessage(subtype="task_started", data={}, task_id="k", description="Review", uuid="u", session_id="s", tool_use_id="t1")
    notified = TaskNotificationMessage(
        subtype="task_notification", data={}, task_id="k", status="completed", output_file="", summary="", uuid="u", session_id="s"
    )
    killed = TaskUpdatedMessage(subtype="task_updated", data={}, task_id="k", patch={"status": "killed"})
    running = TaskUpdatedMessage(subtype="task_updated", data={}, task_id="k", patch={"status": "running"})
    assert translate(started) == [TaskStarted("k", "t1", "Review")]
    assert translate(notified) == [TaskFinished("k", "completed")]
    assert translate(killed) == [TaskFinished("k", "killed")]
    assert translate(running) == []


def test_translate_init_and_result():
    init = SystemMessage(
        subtype="init", data={"agents": ["general-purpose", "plan-reviewer"], "permissionMode": "plan", "claude_code_version": "2.1"}
    )
    result = ResultMessage(
        subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2, session_id="s", total_cost_usd=0.3, result="LISTO"
    )
    assert translate(init) == [SessionInit(("general-purpose", "plan-reviewer"), "plan", "2.1")]
    assert translate(result) == [TurnResult(False, "success", 0.3, "LISTO", None, 2)]


def test_idle_once_a_turn_ends_without_background_tasks():
    tracker = IdleTracker()
    tracker.start_turn()
    tracker.observe(AssistantText("x", None))
    assert not tracker.is_idle
    tracker.observe(_result())
    assert tracker.is_idle


def test_not_idle_while_a_background_task_runs_and_waits_for_the_wake_up_turn():
    tracker = IdleTracker()
    tracker.start_turn()
    tracker.observe(TaskStarted("k", "t1", "Review plan"))
    tracker.observe(_result(0.1))
    assert not tracker.is_idle
    assert not tracker.waiting_for_wake_up
    tracker.observe(TaskFinished("k", "completed"))
    assert not tracker.is_idle
    assert tracker.waiting_for_wake_up
    tracker.observe(AssistantText("revisado", None))
    tracker.observe(_result(0.2))
    assert tracker.is_idle
    assert tracker.last_result.total_cost_usd == 0.2


def test_a_new_turn_forgets_the_previous_result():
    tracker = IdleTracker()
    tracker.observe(_result())
    tracker.start_turn()
    assert not tracker.is_idle
    assert tracker.last_result is None


def _scripted(script: list[tuple[float, object]]):
    """Each entry is (delay before the event, event); after the script ends, receive() blocks forever."""
    pending = list(script)

    async def receive():
        if not pending:
            await anyio.sleep_forever()
        delay, event = pending.pop(0)
        await anyio.sleep(delay)
        return event

    return receive


def _wait(script, grace: float = 0.05):
    tracker = IdleTracker()
    tracker.start_turn()
    seen = []

    async def run():
        with anyio.fail_after(5):
            return await wait_until_idle(_scripted(script), tracker, seen.append, grace)

    return anyio.run(run), seen


def test_wake_up_turn_is_awaited_without_limit_once_it_started():
    old, new = TurnResult(False, "success", 0.1, "espero a plan-reviewer", None, 3), TurnResult(False, "success", 0.3, "listo el plan", None, 4)
    script = [
        (0, TaskStarted("k", "t1", "Review plan")),
        (0, old),
        (0, TaskFinished("k", "completed")),
        (0, AssistantText("retomo", None)),
        (0.2, ToolUse("w", "Write", {}, None)),
        (0, new),
    ]
    result, seen = _wait(script)
    assert result == new
    assert len(seen) == 6


def test_returns_the_last_result_when_no_wake_up_turn_comes():
    old = TurnResult(False, "success", 0.1, "espero", None, 1)
    result, seen = _wait([(0, TaskStarted("k", None, "x")), (0, old), (0, TaskFinished("k", "completed"))])
    assert result == old
    assert seen[:3] == [TaskStarted("k", None, "x"), old, TaskFinished("k", "completed")]
    assert seen[3:] == [WakeUpWaitExpired(0.05)]


def test_background_subagent_activity_between_turns_does_not_cancel_the_wake_up_wait():
    old = TurnResult(False, "success", 0.1, "espero a plan-reviewer", None, 1)
    script = [
        (0, TaskStarted("k", "t1", "Review plan")),
        (0, old),
        (0, ToolUse("r1", "Read", {}, "t1")),
        (0, ToolResult("r1", False, "...", "t1")),
        (0, AssistantText("Sin hallazgos", "t1")),
        (0, TaskFinished("k", "completed")),
    ]
    result, seen = _wait(script)
    assert result == old
    assert seen[-1] == WakeUpWaitExpired(0.05)


def test_waits_without_limit_for_the_first_result_of_a_turn():
    result, _ = _wait([(0.2, AssistantText("pensando", None)), (0.2, _result(0.4))])
    assert result.total_cost_usd == 0.4


def test_wake_up_wait_ends_with_the_first_event_of_the_new_turn():
    tracker = IdleTracker()
    tracker.observe(TaskStarted("k", None, "x"))
    tracker.observe(_result())
    tracker.observe(TaskFinished("k", "completed"))
    assert tracker.waiting_for_wake_up
    tracker.observe(AssistantText("retomo", None))
    assert not tracker.waiting_for_wake_up
    assert not tracker.is_idle


def test_a_task_finishing_inside_the_turn_does_not_start_a_wake_up_wait():
    tracker = IdleTracker()
    tracker.start_turn()
    tracker.observe(TaskStarted("k", None, "x"))
    tracker.observe(TaskFinished("k", "completed"))
    assert not tracker.waiting_for_wake_up


def test_tasks_finishing_inside_the_wake_up_turn_do_not_restart_the_grace_period():
    old, new = TurnResult(False, "success", 0.1, "espero a plan-reviewer", None, 3), TurnResult(False, "success", 0.3, "listo", None, 4)
    script = [
        (0, TaskStarted("k", "t1", "Review plan")),
        (0, old),
        (0, TaskFinished("k", "completed")),
        (0, AssistantText("retomo", None)),
        (0, ToolUse("bg", "Bash", {"run_in_background": True}, None)),
        (0, TaskStarted("b", "bg", "pytest")),
        (0, TaskFinished("b", "completed")),
        (0.2, ToolUse("w", "Write", {}, None)),
        (0, new),
    ]
    result, seen = _wait(script)
    assert result == new
    assert len(seen) == 9
