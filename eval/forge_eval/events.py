from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class SessionInit:
    agents: tuple[str, ...]
    permission_mode: str
    claude_code_version: str


@dataclass(frozen=True)
class AssistantText:
    text: str
    parent_tool_use_id: str | None


@dataclass(frozen=True)
class ToolUse:
    id: str
    name: str
    input: dict[str, Any]
    parent_tool_use_id: str | None


@dataclass(frozen=True)
class ToolResult:
    tool_use_id: str
    is_error: bool
    text: str
    parent_tool_use_id: str | None


@dataclass(frozen=True)
class TaskStarted:
    task_id: str
    tool_use_id: str | None
    description: str


@dataclass(frozen=True)
class TaskFinished:
    task_id: str
    status: str


@dataclass(frozen=True)
class TurnResult:
    is_error: bool
    subtype: str
    total_cost_usd: float | None
    text: str
    terminal_reason: str | None
    num_turns: int


@dataclass(frozen=True)
class WakeUpWaitExpired:
    """No wake-up turn came within the grace period after the last background task finished."""

    grace_seconds: float


@dataclass(frozen=True)
class UserPrompt:
    text: str


@dataclass(frozen=True)
class PermissionAsked:
    tool_name: str
    tool_input: dict[str, Any]


Event = SessionInit | AssistantText | ToolUse | ToolResult | TaskStarted | TaskFinished | TurnResult | WakeUpWaitExpired | UserPrompt | PermissionAsked


def event_to_record(event: Event, elapsed_seconds: float) -> dict[str, Any]:
    return {"type": type(event).__name__, "elapsed_seconds": round(elapsed_seconds, 3), **asdict(event)}

