from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from claude_agent_sdk import (
    TERMINAL_TASK_STATUSES,
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    SystemMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TaskUpdatedMessage,
    TextBlock,
    ToolPermissionContext,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from forge_eval.events import (
    AssistantText,
    AssistantThinking,
    Event,
    SessionInit,
    TaskFinished,
    TaskStarted,
    ToolResult,
    ToolUse,
    SessionState,
    TurnResult,
    WakeUpWaitExpired,
)

DISCONNECT_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class PermissionDecision:
    allow: bool
    updated_input: dict[str, Any] | None = None
    message: str = ""


PermissionHandler = Callable[[str, dict[str, Any]], Awaitable[PermissionDecision]]
EventSink = Callable[[Event], None]


class AgentSession(Protocol):
    async def send(self, prompt: str) -> TurnResult:
        """Send a user message and return the last turn result once the session is idle."""
        ...


@dataclass(frozen=True)
class SessionConfig:
    cwd: Path
    home: Path
    model: str
    max_budget_usd: float


SessionFactory = Callable[[SessionConfig, PermissionHandler, EventSink], AbstractAsyncContextManager[AgentSession]]


DEFERRING_TASK_TYPES = frozenset({"local_agent", "local_workflow"})
SESSION_STATE_ENV = {"CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS": "1"}


def _is_main_thread_activity(event: Event) -> bool:
    """Background subagents keep streaming their own messages between turns; only the main agent starts a turn."""
    if isinstance(event, AssistantText | AssistantThinking | ToolUse | ToolResult):
        return event.parent_tool_use_id is None
    return isinstance(event, SessionInit)


class IdleTracker:
    """Decides when the session is idle, from the CLI's session state.

    A turn result alone is not enough: a background agent that finishes later, or even just before the result,
    wakes the agent into another turn, and the CLI reports "running" until no turn is owed. The session is idle
    once a result arrived, no turn started after it, and the CLI reported "idle" with no background agent running
    (older CLIs report "idle" at every turn end, so an "idle" seen while an agent ran does not count once it ends;
    the next turn's result or "idle" does, as in the SDK). Without state events only the agents count. Background shells
    are not counted: they may never end and do not keep the CLI running.
    """

    def __init__(self) -> None:
        self._running_agents: set[str] = set()
        self._last_result: TurnResult | None = None
        self._between_turns = False
        self._state: str | None = None
        self._reports_state = False
        self._idle_confirmed = False

    def observe(self, event: Event) -> None:
        if isinstance(event, TaskStarted):
            if event.task_type in DEFERRING_TASK_TYPES:
                self._running_agents.add(event.task_id)
                self._idle_confirmed = False
        elif isinstance(event, TaskFinished):
            self._running_agents.discard(event.task_id)
        elif isinstance(event, SessionState):
            self._state = event.state
            self._reports_state = True
            self._idle_confirmed = event.state == "idle" and not self._running_agents
        elif isinstance(event, TurnResult):
            self._last_result = event
            self._between_turns = True
        elif _is_main_thread_activity(event):
            self._between_turns = False

    def start_turn(self) -> None:
        self._last_result = None
        self._between_turns = False
        self._state = None
        self._idle_confirmed = False

    @property
    def last_result(self) -> TurnResult | None:
        return self._last_result

    @property
    def is_idle(self) -> bool:
        if self._last_result is None or not self._between_turns:
            return False
        if self._reports_state:
            return self._idle_confirmed
        return not self._running_agents

    @property
    def needs_ceiling(self) -> bool:
        """Between turns with the CLI still busy but no background agent left: a new turn should come soon."""
        return self._last_result is not None and self._between_turns and not self._running_agents and not self.is_idle


async def wait_until_idle(
    receive: Callable[[], Awaitable[Event]], tracker: IdleTracker, on_event: EventSink, ceiling_seconds: float
) -> TurnResult:
    while not tracker.is_idle:
        if tracker.needs_ceiling:
            with anyio.move_on_after(ceiling_seconds) as scope:
                event = await receive()
            if scope.cancelled_caught:
                on_event(WakeUpWaitExpired(ceiling_seconds))
                break
        else:
            event = await receive()
        tracker.observe(event)
        on_event(event)
    return tracker.last_result


def _block_text(content: str | list[dict[str, Any]] | None) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "\n".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)


def translate(message: object) -> list[Event]:
    """Map an SDK message to our own events; messages we do not measure map to nothing."""
    if isinstance(message, AssistantMessage):
        events: list[Event] = []
        for block in message.content:
            if isinstance(block, TextBlock):
                events.append(AssistantText(block.text, message.parent_tool_use_id))
            elif isinstance(block, ToolUseBlock):
                events.append(ToolUse(block.id, block.name, block.input, message.parent_tool_use_id))
        return events or [AssistantThinking(message.parent_tool_use_id)]
    if isinstance(message, UserMessage) and isinstance(message.content, list):
        return [
            ToolResult(block.tool_use_id, bool(block.is_error), _block_text(block.content), message.parent_tool_use_id)
            for block in message.content
            if isinstance(block, ToolResultBlock)
        ]
    if isinstance(message, TaskStartedMessage):
        return [TaskStarted(message.task_id, message.tool_use_id, message.description, message.task_type)]
    if isinstance(message, TaskNotificationMessage):
        return [TaskFinished(message.task_id, message.status)]
    if isinstance(message, TaskUpdatedMessage):
        status = message.status or message.patch.get("status")
        return [TaskFinished(message.task_id, status)] if status in TERMINAL_TASK_STATUSES else []
    if isinstance(message, SystemMessage) and message.subtype == "session_state_changed":
        return [SessionState(str(message.data.get("state", "")))]
    if isinstance(message, SystemMessage) and message.subtype == "init":
        data = message.data
        agents = tuple(agent if isinstance(agent, str) else agent.get("name", "") for agent in data.get("agents", []))
        return [SessionInit(agents, str(data.get("permissionMode", "")), str(data.get("claude_code_version", "")))]
    if isinstance(message, ResultMessage):
        return [TurnResult(message.is_error, message.subtype, message.total_cost_usd, message.result or "", message.terminal_reason, message.num_turns)]
    return []


class SdkAgentSession:
    """Adapter over ClaudeSDKClient. Starts in plan mode with the given HOME's user settings."""

    def __init__(
        self, config: SessionConfig, on_permission: PermissionHandler, on_event: EventSink, wake_up_ceiling_seconds: float = 600
    ) -> None:
        self._config = config
        self._on_permission = on_permission
        self._on_event = on_event
        self._wake_up_ceiling_seconds = wake_up_ceiling_seconds
        self._tracker = IdleTracker()
        self._exit_stack = AsyncExitStack()
        self._client: ClaudeSDKClient | None = None
        self._events: MemoryObjectReceiveStream[Event] | None = None

    async def _can_use_tool(
        self, tool_name: str, tool_input: dict[str, Any], context: ToolPermissionContext
    ) -> PermissionResultAllow | PermissionResultDeny:
        decision = await self._on_permission(tool_name, tool_input)
        if decision.allow:
            return PermissionResultAllow(updated_input=decision.updated_input)
        return PermissionResultDeny(message=decision.message)

    def _options(self) -> ClaudeAgentOptions:
        return ClaudeAgentOptions(
            cwd=str(self._config.cwd),
            model=self._config.model,
            permission_mode="plan",
            setting_sources=["user", "project"],
            can_use_tool=self._can_use_tool,
            max_budget_usd=self._config.max_budget_usd,
            env={"HOME": str(self._config.home), **SESSION_STATE_ENV},
        )

    async def _pump(self, client: ClaudeSDKClient, sink: MemoryObjectSendStream[Event]) -> None:
        async with sink:
            async for message in client.receive_messages():
                for event in translate(message):
                    await sink.send(event)

    async def __aenter__(self) -> "SdkAgentSession":
        stack = self._exit_stack
        await stack.__aenter__()
        self._client = ClaudeSDKClient(self._options())
        await self._client.connect()
        stack.push_async_callback(self._disconnect)
        sink, self._events = anyio.create_memory_object_stream[Event](max_buffer_size=1000)
        task_group = await stack.enter_async_context(anyio.create_task_group())
        stack.callback(task_group.cancel_scope.cancel)
        task_group.start_soon(self._pump, self._client, sink)
        return self

    async def _disconnect(self) -> None:
        with anyio.CancelScope(shield=True), anyio.move_on_after(DISCONNECT_TIMEOUT_SECONDS):
            await self._client.disconnect()

    async def __aexit__(self, *exc_info: object) -> bool | None:
        return await self._exit_stack.__aexit__(*exc_info)

    async def _receive(self) -> Event:
        try:
            return await self._events.receive()
        except anyio.EndOfStream:
            raise RuntimeError("agent session ended before becoming idle") from None

    async def send(self, prompt: str) -> TurnResult:
        self._tracker.start_turn()
        await self._client.query(prompt)
        return await wait_until_idle(self._receive, self._tracker, self._on_event, self._wake_up_ceiling_seconds)


def sdk_session_factory(wake_up_ceiling_seconds: float = 600) -> SessionFactory:
    def factory(config: SessionConfig, on_permission: PermissionHandler, on_event: EventSink) -> SdkAgentSession:
        return SdkAgentSession(config, on_permission, on_event, wake_up_ceiling_seconds)

    return factory
