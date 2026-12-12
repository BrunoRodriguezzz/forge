import anyio
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from forge_eval.events import (
    AssistantText,
    AssistantThinking,
    SessionInit,
    TaskFinished,
    TaskStarted,
    ToolResult,
    ToolUse,
    SessionState,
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
    started = TaskStartedMessage(
        subtype="task_started", data={}, task_id="k", description="Review", uuid="u", session_id="s", tool_use_id="t1", task_type="local_agent"
    )
    notified = TaskNotificationMessage(
        subtype="task_notification", data={}, task_id="k", status="completed", output_file="", summary="", uuid="u", session_id="s"
    )
    killed = TaskUpdatedMessage(subtype="task_updated", data={}, task_id="k", patch={"status": "killed"})
    running = TaskUpdatedMessage(subtype="task_updated", data={}, task_id="k", patch={"status": "running"})
    assert translate(started) == [TaskStarted("k", "t1", "Review", "local_agent")]
    assert translate(notified) == [TaskFinished("k", "completed")]
    assert translate(killed) == [TaskFinished("k", "killed")]
    assert translate(running) == []


def test_translate_session_state():
    message = SystemMessage(subtype="session_state_changed", data={"state": "idle"})
    assert translate(message) == [SessionState("idle")]


def test_translate_init_and_result():
    init = SystemMessage(
        subtype="init", data={"agents": ["general-purpose", "plan-reviewer"], "permissionMode": "plan", "claude_code_version": "2.1"}
    )
    result = ResultMessage(
        subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2, session_id="s", total_cost_usd=0.3, result="LISTO"
    )
    assert translate(init) == [SessionInit(("general-purpose", "plan-reviewer"), "plan", "2.1")]
    assert translate(result) == [TurnResult(False, "success", 0.3, "LISTO", None, 2)]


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


def _wait(script, ceiling: float = 0.05, tracker: IdleTracker | None = None):
    tracker = tracker or IdleTracker()
    tracker.start_turn()
    seen = []

    async def run():
        with anyio.fail_after(5):
            return await wait_until_idle(_scripted(script), tracker, seen.append, ceiling)

    return anyio.run(run), seen


def _turn(text: str, cost: float = 0.1) -> TurnResult:
    return TurnResult(False, "success", cost, text, "completed", 1)


RUNNING, IDLE = SessionState("running"), SessionState("idle")
AGENT = TaskStarted("a", "t1", "Run sleep", "local_agent")
SHELL = TaskStarted("s", "t2", "sleep 600", "local_bash")


def test_observed_background_agent_sequence_returns_the_wake_up_result():
    old, new = _turn("espero"), _turn("recibido: hecho", 0.2)
    script = [
        (0, RUNNING),
        (0, ToolUse("t1", "Agent", {}, None)),
        (0, AGENT),
        (0, ToolUse("t2", "Bash", {"run_in_background": True}, None)),
        (0, SHELL),
        (0, AssistantText("espero", None)),
        (0, old),
        (0, TaskStarted("x", "sub", "Wait 20 seconds", "local_bash")),
        (0.2, TaskFinished("a", "completed")),
        (0, AssistantText("recibido: hecho", None)),
        (0, new),
        (0, IDLE),
    ]
    result, seen = _wait(script)
    assert result == new
    assert len(seen) == len(script)


def test_a_turn_owed_after_an_agent_that_finished_before_the_result_is_awaited():
    old, new = _turn("espero a plan-reviewer"), _turn("plan listo")
    script = [
        (0, RUNNING),
        (0, AGENT),
        (0, TaskFinished("a", "completed")),
        (0, old),
        (0.02, AssistantText("retomo", None)),
        (0.2, ToolUse("w", "Write", {}, None)),
        (0, new),
        (0, IDLE),
    ]
    result, seen = _wait(script)
    assert result == new
    assert not any(isinstance(event, WakeUpWaitExpired) for event in seen)


def test_idle_reported_just_before_the_result_counts():
    result, _ = _wait([(0, RUNNING), (0, AssistantText("ok", None)), (0, IDLE), (0, _turn("ok"))])
    assert result.text == "ok"


def test_an_idle_state_left_from_the_previous_turn_is_ignored():
    tracker = IdleTracker()
    tracker.observe(IDLE)
    result, _ = _wait([(0, RUNNING), (0, _turn("first")), (0.02, AssistantText("more", None)), (0, _turn("second")), (0, IDLE)], tracker=tracker)
    assert result.text == "second"


def test_no_ceiling_while_a_background_agent_runs():
    old, new = _turn("espero"), _turn("listo")
    script = [
        (0, RUNNING),
        (0, AGENT),
        (0, old),
        (0.2, ToolUse("r", "Read", {}, "t1")),
        (0.2, TaskFinished("a", "completed")),
        (0, AssistantText("retomo", None)),
        (0, new),
        (0, IDLE),
    ]
    result, seen = _wait(script)
    assert result == new
    assert not any(isinstance(event, WakeUpWaitExpired) for event in seen)


def test_ceiling_expires_when_the_cli_stays_busy_and_no_turn_comes():
    old = _turn("espero")
    result, seen = _wait([(0, RUNNING), (0, AGENT), (0, old), (0, TaskFinished("a", "completed"))])
    assert result == old
    assert seen[-1] == WakeUpWaitExpired(0.05)


def test_a_background_shell_that_never_ends_does_not_block_idleness():
    result, seen = _wait([(0, RUNNING), (0, SHELL), (0, _turn("LISTO")), (0, IDLE)])
    assert result.text == "LISTO"
    assert not any(isinstance(event, WakeUpWaitExpired) for event in seen)


def test_without_state_events_a_result_with_no_agents_running_is_idle():
    result, _ = _wait([(0, AssistantText("ok", None)), (0, _turn("ok"))])
    assert result.text == "ok"


def test_without_state_events_a_running_agent_is_awaited_but_a_later_turn_cannot_be_known():
    old = _turn("espero")
    script = [(0, AGENT), (0, old), (0.2, TaskFinished("a", "completed")), (0, AssistantText("retomo", None))]
    result, seen = _wait(script)
    assert result == old
    assert seen[-1] == TaskFinished("a", "completed")


def test_a_long_silence_before_the_first_result_does_not_end_the_wait():
    result, seen = _wait([(0, RUNNING), (0.2, AssistantText("pensando", None)), (0.2, _turn("ok")), (0, IDLE)])
    assert result.text == "ok"
    assert not any(isinstance(event, WakeUpWaitExpired) for event in seen)


def test_permission_requests_inside_a_turn_do_not_end_it():
    requires_action = SessionState("requires_action")
    script = [(0, RUNNING), (0, ToolUse("e", "Edit", {}, None)), (0, requires_action), (0.1, RUNNING), (0, ToolResult("e", False, "ok", None)), (0, _turn("ok")), (0, IDLE)]
    result, _ = _wait(script)
    assert result.text == "ok"


def test_an_idle_report_with_an_agent_still_running_is_not_trusted():
    old, new = _turn("espero al revisor"), _turn("revisado")
    script = [(0, RUNNING), (0, AGENT), (0, old), (0, IDLE), (0.1, TaskFinished("a", "completed")), (0, AssistantText("retomo", None)), (0, new), (0, IDLE)]
    result, _ = _wait(script, ceiling=1)
    assert result == new


def test_a_thinking_only_message_counts_as_a_turn_under_way():
    old, new = _turn("espero"), _turn("listo")
    script = [(0, RUNNING), (0, AGENT), (0, TaskFinished("a", "completed")), (0, old), (0.02, AssistantThinking(None)), (0.2, AssistantText("retomo", None)), (0, new), (0, IDLE)]
    result, seen = _wait(script)
    assert result == new
    assert not any(isinstance(event, WakeUpWaitExpired) for event in seen)


def test_translate_thinking_only_message():
    message = AssistantMessage(content=[ThinkingBlock("hmm", "sig")], model="m")
    assert translate(message) == [AssistantThinking(None)]
